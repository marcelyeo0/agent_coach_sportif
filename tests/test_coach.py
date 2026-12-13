"""Tests rapides de la logique pure, sans aucun appel réseau (tout est simulé).

Lancer : python -m unittest discover -s tests -v
"""
import unittest
from datetime import datetime
from unittest import mock

import requests

from pathlib import Path

from coach import calendar_ics, config, gcal, llm, main

MONDAY = datetime(2026, 12, 14)


# ---------------------------------------------------------------- JSON des séances
class ParseSessionsTest(unittest.TestCase):
    def test_json_valide_avec_balises(self):
        raw = """Voici :
```json
[{"jour": "2026-12-16", "debut": "18:30", "duree_min": 40, "sport": "course",
  "titre": "Footing facile", "detail": "FC < 155"}]
```"""
        out = gcal.parse_sessions(raw, MONDAY)
        self.assertEqual(out, [{"jour": "2026-12-16", "debut": "18:30", "duree_min": 40, "sport": "course",
                                "titre": "Footing facile", "detail": "FC < 155"}])

    def test_entrees_invalides_ignorees(self):
        raw = """[
          {"jour": "2026-12-15", "debut": "7:05", "duree_min": 60, "sport": "Vélo", "titre": "Z2", "detail": ""},
          {"jour": "2026-12-22", "debut": "18:00", "duree_min": 60, "sport": "velo", "titre": "hors semaine"},
          {"jour": "2026-12-15", "debut": "25:00", "duree_min": 60, "sport": "velo", "titre": "heure"},
          {"jour": "2026-12-15", "debut": "18:00", "duree_min": "60", "sport": "velo", "titre": "durée texte"},
          {"jour": "2026-12-15", "debut": "18:00", "duree_min": true, "sport": "velo", "titre": "booléen"},
          {"jour": "2026-12-15", "debut": "18:00", "duree_min": 2, "sport": "velo", "titre": "trop court"},
          {"jour": "2026-12-15", "debut": "18:00", "duree_min": 60, "sport": "natation", "titre": "sport"},
          {"jour": "2026-12-15", "debut": "18:00", "duree_min": 60, "sport": "salle", "titre": "  "},
          {"jour": "pas une date", "debut": "18:00", "duree_min": 60, "sport": "salle", "titre": "x"},
          {"debut": "18:00", "duree_min": 60, "sport": "salle", "titre": "sans jour"},
          "pas un objet",
          {"jour": "2026-12-19", "debut": "10:00", "duree_min": 45.0, "sport": "salle", "titre": "Jambes"}
        ]"""
        out = gcal.parse_sessions(raw, MONDAY)
        self.assertEqual([s["titre"] for s in out], ["Z2", "Jambes"])
        self.assertEqual(out[0]["debut"], "07:05")
        self.assertEqual(out[0]["sport"], "velo")
        self.assertEqual(out[1]["duree_min"], 45)
        self.assertEqual(out[1]["detail"], "")

    def test_reponse_non_json(self):
        self.assertEqual(gcal.parse_sessions("désolé, pas de plan", MONDAY), [])
        self.assertEqual(gcal.parse_sessions("[{cassé", MONDAY), [])
        self.assertEqual(gcal.parse_sessions(None, MONDAY), [])
        self.assertEqual(gcal.parse_sessions('{"jour": "2026-12-15"}', MONDAY), [])


class CoachEventTest(unittest.TestCase):
    def test_double_marquage_obligatoire(self):
        ok = {"summary": "🚴 Z2", "extendedProperties": {"private": {"coach": "1", "semaine": "2026-S51"}}}
        self.assertTrue(gcal.is_coach_event(ok))
        self.assertFalse(gcal.is_coach_event({"summary": "🚴 Z2"}))  # pas de propriété
        self.assertFalse(gcal.is_coach_event({"summary": "Exam maths",
                                              "extendedProperties": {"private": {"coach": "1"}}}))  # pas d'emoji
        self.assertFalse(gcal.is_coach_event({"summary": "🏃 Run",
                                              "extendedProperties": {"shared": {"coach": "1"}}}))

    def test_suppression_refusee_si_pas_au_coach(self):
        service = mock.Mock()
        with self.assertRaises(PermissionError):
            gcal._delete(service, {"id": "x", "summary": "Anniversaire"})
        service.events.assert_not_called()

    def test_replace_week_ne_supprime_que_le_coach(self):
        coach_ev = {"id": "a", "summary": "🏋️ Jambes",
                    "extendedProperties": {"private": {"coach": "1", "semaine": "2026-S51"}}}
        autre = {"id": "b", "summary": "Exam", "extendedProperties": {"private": {"coach": "1"}}}
        service = mock.MagicMock()
        service.events.return_value.list.return_value.execute.return_value = {"items": [coach_ev, autre]}
        seance = {"jour": "2026-12-16", "debut": "18:30", "duree_min": 40, "sport": "course",
                  "titre": "Footing", "detail": "FC < 155"}
        with mock.patch.object(gcal, "_service", return_value=service), \
                mock.patch.object(config, "GCAL_ID", "moi@example.com"):
            n = gcal.replace_week([seance], "2026-S51", MONDAY)
        self.assertEqual(n, 1)
        deleted = [c.kwargs["eventId"] for c in service.events.return_value.delete.call_args_list]
        self.assertEqual(deleted, ["a"])
        body = service.events.return_value.insert.call_args.kwargs["body"]
        self.assertEqual(body["summary"], "🏃 Footing")
        self.assertEqual(body["extendedProperties"]["private"], {"coach": "1", "semaine": "2026-S51"})
        self.assertEqual(body["end"]["dateTime"], "2026-12-16T19:10:00")


# ---------------------------------------------------------------- activités à commenter
def _act(i, start, commented=False):
    return {"id": i, "name": f"act{i}", "start": start, "commented": commented}


class ActivitiesToCommentTest(unittest.TestCase):
    NOW = datetime(2026, 12, 13, 20, 0)

    def test_selection(self):
        acts = {"1": _act(1, "2026-12-13T08:00:00Z"),
                "2": _act(2, "2026-12-12T09:00:00Z"),
                "3": _act(3, "2026-12-13T07:00:00Z", commented=True),
                "4": _act(4, "2026-12-01T10:00:00Z")}
        recent, old = main.activities_to_comment(acts, self.NOW)
        self.assertEqual(recent, ["2", "1"])  # de la plus ancienne à la plus récente
        self.assertEqual(old, ["4"])

    def test_commentee_seulement_apres_envoi_reussi(self):
        acts = {"1": _act(1, "2026-12-13T08:00:00Z"), "2": _act(2, "2026-12-12T09:00:00Z"),
                "4": _act(4, "2026-12-01T10:00:00Z")}
        store = {"acts": acts}

        def load():
            return {k: dict(v) for k, v in store["acts"].items()}

        def save(a):
            store["acts"] = {k: dict(v) for k, v in a.items()}

        def feedback(a):
            if a["id"] == 2:
                raise RuntimeError("LLM en panne")
            return "bravo"

        with mock.patch.object(main.state, "load_activities", side_effect=load), \
                mock.patch.object(main.state, "save_activities", side_effect=save), \
                mock.patch.object(main.brain, "activity_feedback", side_effect=feedback), \
                mock.patch.object(main.tg, "send_message") as send, \
                mock.patch("traceback.print_exc"):
            main.comment_pending_activities(self.NOW)
        send.assert_called_once_with("bravo")
        self.assertTrue(store["acts"]["1"]["commented"])
        self.assertFalse(store["acts"]["2"]["commented"])  # sera retentée au prochain sync
        self.assertTrue(store["acts"]["4"]["commented"])  # trop vieille : sans message

    def test_envoi_telegram_rate(self):
        store = {"acts": {"1": _act(1, "2026-12-13T08:00:00Z")}}
        with mock.patch.object(main.state, "load_activities", side_effect=lambda: dict(store["acts"])), \
                mock.patch.object(main.state, "save_activities", side_effect=lambda a: store.update(acts=a)), \
                mock.patch.object(main.brain, "activity_feedback", return_value="ok"), \
                mock.patch.object(main.tg, "send_message", side_effect=requests.ConnectionError()), \
                mock.patch("traceback.print_exc"):
            main.comment_pending_activities(self.NOW)
        self.assertFalse(store["acts"]["1"]["commented"])


# ---------------------------------------------------------------- LLM principal / secours
def _response(content, finish="stop", status=200):
    r = mock.Mock()
    r.status_code = status
    r.json.return_value = {"choices": [{"message": {"content": content}, "finish_reason": finish}]}
    if status >= 400:
        r.raise_for_status.side_effect = requests.HTTPError(f"{status} Error")
    else:
        r.raise_for_status.return_value = None
    return r


class LlmTest(unittest.TestCase):
    def setUp(self):
        patches = {"LLM_BASE_URL": "https://principal/v1", "LLM_API_KEY": "k1", "LLM_MODEL": "gemini",
                   "LLM_REASONING_EFFORT": "low", "LLM_FALLBACK_BASE_URL": "https://secours/v1",
                   "LLM_FALLBACK_API_KEY": "k2", "LLM_FALLBACK_MODEL": "general_nothink"}
        for k, v in patches.items():
            p = mock.patch.object(config, k, v)
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch("builtins.print")
        p.start()
        self.addCleanup(p.stop)

    def test_principal_ok_avec_reasoning_effort(self):
        with mock.patch.object(llm.requests, "post", return_value=_response("<think>hmm</think> Salut")) as post:
            self.assertEqual(llm.chat([{"role": "user", "content": "x"}]), "Salut")
        post.assert_called_once()
        self.assertTrue(post.call_args.args[0].startswith("https://principal"))
        self.assertEqual(post.call_args.kwargs["json"]["reasoning_effort"], "low")
        self.assertEqual(post.call_args.kwargs["json"]["max_tokens"], 3000)

    def test_reessai_double_max_tokens_si_vide(self):
        with mock.patch.object(llm.requests, "post",
                               side_effect=[_response(None, "length"), _response("Bonjour")]) as post:
            self.assertEqual(llm.chat([], max_tokens=1000), "Bonjour")
        self.assertEqual([c.kwargs["json"]["max_tokens"] for c in post.call_args_list], [1000, 2000])
        self.assertTrue(all(c.args[0].startswith("https://principal") for c in post.call_args_list))

    def test_secours_si_vide_apres_reessai(self):
        with mock.patch.object(llm.requests, "post",
                               side_effect=[_response("", "length"), _response("", "length"),
                                            _response("Secours OK")]) as post:
            self.assertEqual(llm.chat([], max_tokens=1000), "Secours OK")
        last = post.call_args_list[-1]
        self.assertTrue(last.args[0].startswith("https://secours"))
        self.assertNotIn("reasoning_effort", last.kwargs["json"])
        self.assertEqual(last.kwargs["json"]["model"], "general_nothink")
        self.assertEqual(last.kwargs["headers"]["Authorization"], "Bearer k2")

    def test_secours_si_429_et_timeout(self):
        for error in (_response("", status=429), requests.Timeout("lent")):
            with mock.patch.object(llm.requests, "post", side_effect=[error, _response("Secours")]) as post:
                self.assertEqual(llm.chat([]), "Secours")
            self.assertEqual(post.call_count, 2)

    def test_modele_du_plan_bascule_aussi(self):
        with mock.patch.object(llm.requests, "post",
                               side_effect=[_response("", status=503), _response("Plan")]) as post:
            self.assertEqual(llm.chat([], model="gemini-pro", max_tokens=8000), "Plan")
        self.assertEqual(post.call_args_list[0].kwargs["json"]["model"], "gemini-pro")
        self.assertEqual(post.call_args_list[1].kwargs["json"]["model"], "general_nothink")

    def test_sans_secours_l_erreur_remonte(self):
        with mock.patch.object(config, "LLM_FALLBACK_API_KEY", None), \
                mock.patch.object(llm.requests, "post", return_value=_response("", status=500)):
            with self.assertRaises(requests.HTTPError):
                llm.chat([])


# ---------------------------------------------------------------- emploi du temps ADE (iCal supplémentaire)
class AgendaFusionTest(unittest.TestCase):
    ICS = (Path(__file__).parent / "fixtures" / "ade_sample.ics").read_bytes()

    def test_nettoyage_des_titres(self):
        self.assertEqual(calendar_ics.clean_title("**ZZ2 - C++ - CM"), "C++ - CM")
        self.assertEqual(calendar_ics.clean_title("*ZZ2 - C ++ TP groupe 32"), "C ++ TP groupe 32")
        self.assertEqual(calendar_ics.clean_title("Conférences Entreprise"), "Conférences Entreprise")

    def test_flux_ade_fusionne_et_examens_reperes(self):
        resp = mock.Mock(content=self.ICS)
        resp.raise_for_status = mock.Mock()
        with mock.patch.object(config, "EXTRA_ICS_URLS", ["https://ade.example/cal"]), \
                mock.patch.object(config, "CALENDAR_ICS_URL", None), \
                mock.patch.object(gcal, "configured", return_value=False), \
                mock.patch.object(calendar_ics.requests, "get", return_value=resp):
            events = calendar_ics.events_between(datetime(2027, 1, 4), datetime(2027, 1, 12))
            texte = calendar_ics.next_week_text(datetime(2027, 1, 8))
        self.assertEqual([e["titre"] for e in events],
                         ["C++ - CM", "C ++ TP groupe 32", "Examen S1 session 1 - C++"])
        self.assertEqual([e["examen"] for e in events], [False, False, True])
        self.assertIn("⚠️ EXAMEN · Examen S1 session 1 - C++", texte)
        self.assertIn("lun 11/01 15:45-17:45", texte)  # heure de Paris, pas UTC

    def test_flux_en_panne_ne_casse_rien(self):
        with mock.patch.object(config, "EXTRA_ICS_URLS", ["https://ade.example/cal"]), \
                mock.patch.object(config, "CALENDAR_ICS_URL", None), \
                mock.patch.object(gcal, "configured", return_value=False), \
                mock.patch.object(calendar_ics.requests, "get", side_effect=requests.ConnectionError("down")):
            self.assertEqual(calendar_ics.events_between(datetime(2027, 1, 4), datetime(2027, 1, 12)), [])
            self.assertEqual(calendar_ics.upcoming_exams_text(datetime(2027, 1, 4)), "")

    def test_agendas_google_en_lecture_seule(self):
        appels = []

        def fake_raw(service, start, end, private_filters=None, calendar_id=None):
            appels.append(calendar_id)
            if calendar_id == "casse@group":
                raise RuntimeError("404")
            return [{"summary": f"ev {calendar_id or 'principal'}", "start": {"date": "2027-01-05"},
                     "end": {"date": "2027-01-06"}}]

        with mock.patch.object(config, "GCAL_READ_IDS", ["god@gmail.com", "casse@group"]), \
                mock.patch.object(gcal, "_service", return_value=None), \
                mock.patch.object(gcal, "_raw_events", side_effect=fake_raw):
            out = gcal.events_between(datetime(2027, 1, 4), datetime(2027, 1, 12))
        self.assertEqual(appels, [None, "god@gmail.com", "casse@group"])
        self.assertEqual([e["titre"] for e in out], ["ev principal", "ev god@gmail.com"])


if __name__ == "__main__":
    unittest.main()

@echo off
REM Lancé par le Planificateur de tâches Windows toutes les 5 minutes.
cd /d "%~dp0"
".venv\Scripts\python.exe" -m coach tick >> data\tick.log 2>&1

import sys

from .main import main

# Windows + sortie redirigée vers data/tick.log : la console est en cp1252, un caractère
# comme « → » ferait planter un print. On remplace les caractères impossibles au lieu de planter.
for stream in (sys.stdout, sys.stderr):
    if hasattr(stream, "reconfigure"):
        stream.reconfigure(errors="replace")

main(sys.argv)

# Nahtklar

Die App, die dir Nähen beibringt. Installierbare Web-App (PWA), ausgeliefert über GitHub Pages aus dem Ordner `docs/` unter https://nahtklar.de.

- `quelle/index.html`: die App (alle Texte zentral im Block `TEXT.de`, für Übersetzungen kopieren)
- `quelle/build_site.py`: baut daraus `docs/` (lokale Schriften, Manifest, Offline-Speicher). Nach jeder Änderung ausführen: `python3 quelle/build_site.py`
- `quelle/gen_schnitte.py`: erzeugt die Schnitt-PDFs (A4) und Vorschauen
- `quelle/logo/`: Logo „Knopf-N“

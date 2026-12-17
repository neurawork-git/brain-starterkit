---
description: SQLite-Volltextindex über die Markdown-Dateien bauen, aktualisieren, prüfen oder löschen (optional, abgeleitet)
---

# Index — die Suche beschleunigen, ohne die Wahrheit zu verschieben

Die Markdown-Dateien bleiben die einzige Wahrheit. Der Index ist eine abgeleitete
SQLite-Datei (`$BRAIN_ROOT/.index/brain.sqlite`, nicht im Git: der Ordner legt beim Bauen eine eigene `.gitignore` mit `*` an), jederzeit löschbar und aus den
Dateien neu baubar. Er beschleunigt nur das Einspielen vor jedem Prompt; ohne ihn läuft alles wie
bisher über die Dateisuche. Er lohnt sich erst bei einigen tausend Nodes
(Zahlen: `docs/stufe-7-mcp-und-index.md`).

Aufruf: `/index` (zeigt den Status), `/index bauen`, `/index aktualisieren`, `/index pruefen`,
`/index loeschen`.

## Voraussetzung

`$BRAIN_ROOT` muss gesetzt sein. Ist es das nicht, melde es und brich ab — rate keinen Pfad.

## Ausführen

`${CLAUDE_PLUGIN_ROOT}` setzt Claude Code beim Laden dieses Befehls auf den Pfad des Plugins ein
([Doku](https://code.claude.com/docs/en/plugins-reference#environment-variables)). Steht im Aufruf
noch der Platzhalter selbst, wurde der Befehl ohne das Plugin kopiert; dann gilt statt seiner der
Ordner `plugins/brain-kit/` des geklonten Repos.

Je nach Argument genau einen dieser Aufrufe, die Ausgabe unverändert wiedergeben:

```bash
python "${CLAUDE_PLUGIN_ROOT}/scripts/brain_index.py" status          # ohne Argument
python "${CLAUDE_PLUGIN_ROOT}/scripts/brain_index.py" bauen           # löscht und baut neu
python "${CLAUDE_PLUGIN_ROOT}/scripts/brain_index.py" aktualisieren   # nur Geändertes
python "${CLAUDE_PLUGIN_ROOT}/scripts/brain_index.py" pruefen         # Index gegen Dateien
python "${CLAUDE_PLUGIN_ROOT}/scripts/brain_index.py" loeschen        # nur .index/
```

## Regeln

- **Nur `.index/` wird angelegt oder gelöscht, nie eine Markdown-Datei.**
- Meldet das Skript, dass SQLite kein FTS5 hat oder die Datei defekt ist: Das ist kein
  Fehler des Brains. Die Dateisuche läuft weiter; `/index bauen` heilt eine defekte Datei.
- Der Hook zieht den Index beim nächsten Prompt selbst nach. `/index aktualisieren` braucht
  man nur, wenn man es vorab will. `BRAIN_KIT_INDEX=aus` in `env` schaltet den Index-Weg ab.
- Kein Modellaufruf, keine Kosten.

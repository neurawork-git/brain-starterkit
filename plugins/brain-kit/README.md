# brain-kit

Gedächtnis aus Markdown-Nodes für Claude Code: **Hooks** für die Automatik, **acht
Befehle** für den Handgriff, dazu optional ein SQLite-Index und ein lokaler MCP-Dienst. Version 1.2.2, Apache-2.0.

```
/plugin marketplace add https://github.com/neurawork-git/brain-starterkit
/plugin install brain-kit@brain-starterkit
```

Die volle HTTPS-URL ist Absicht: Die Kurzform `neurawork-git/brain-starterkit` klont per
SSH und scheitert ohne hinterlegten SSH-Schlüssel. Danach Sitzung neu starten — Hooks und
Befehlsliste werden beim Start eingelesen.

Einrichtung, die Einträge in `settings.json` und der Prüfschritt stehen im
[README des Repos](../../README.md#von-hand-loslegen-claude-code-mit-plugin).

## Voraussetzung

`BRAIN_ROOT` als **absoluter** Pfad in `~/.claude/settings.json`, in `env`:

```json
{ "env": { "BRAIN_ROOT": "C:/Pfad/zu/deinem/vault" } }
```

Ohne die Variable tun die Hooks nichts (der Wrapper startet nicht einmal Python) und
brechen die Befehle mit einer Meldung ab, statt einen Pfad zu raten (`/daily-summary`
schreibt dann einen Bericht nur aus den Commits). Der Vault muss der Konvention folgen — Skelett und Prüfskript
liegen im [`vault/`](../../vault/) des Repos, das Format erklärt
[Stufe 1](../../docs/stufe-1-konvention.md).

Außerdem: Python 3.9+ als `python`, `python3` oder `py`, `bash`, für das Sichern und
Verdichten der Befehl `claude`. Keine Python-Pakete.

## Hooks

| Ereignis | Skript | Zweck |
|---|---|---|
| `UserPromptSubmit` | `hooks/inject.py` | Bei Prompts ab acht Zeichen: sucht im Graphen, geht eine Kante weiter, spielt die besten fünf **gültigen** Treffer als Einzeiler ein. Lokal, kein Modell. Protokoll nach `.inject-log/` mit den Begriffen, die einen Node trafen (nie der Prompt), und `load_ms`/`search_ms` |
| `SessionEnd` | `hooks/capture.py end` | Reicht das Transkript sofort an `engine/flush.py` weiter, losgelöst (SessionEnd hat nur 1,5 s); dort wird gezogen, geschwärzt und gesichert |
| `PreCompact` | `hooks/capture.py compact` | zieht die neuen Turns selbst, schwärzt sie, startet `engine/flush.py`, bevor Claude Code den Kontext zusammenfasst |
| `SessionStart` | `hooks/compile_trigger.py` | Ist ein früheres Tageslog unverarbeitet, startet `engine/compile.py` im Hintergrund (atomare Sperre, 4 h Pause nach Fehlern); startet liegengebliebene Auszüge neu; weist auf eine zu lange `MEMORY.md` hin; zieht einen vorhandenen SQLite-Index nach; startet nur mit `BRAIN_KIT_MCP=an` den lokalen MCP-Dienst |
| `PostToolUse` (`Write\|Edit`) | `hooks/linkcheck.py` | Meldet tote `[[wikilinks]]` und Markdown-Links in Brain-Dateien |

Aufgerufen werden sie als `bash "${CLAUDE_PLUGIN_ROOT}/hooks/py.sh" <skript>`. Der
Wrapper `hooks/py.sh` sucht das erste funktionierende `python`, `python3` oder `py`, merkt
es sich in `$BRAIN_ROOT/.state/python` (die Probe läuft nur einmal) und endet ohne Python
still mit Exit 0.

**Regeln, die für jeden Hook gelten:** Exit 0 immer, auch bei Fehlern. Ohne `BRAIN_ROOT`
still nichts. In `claude -p`-Kindprozessen (`BRAIN_KIT_CHILD`) sofort beenden. Geschrieben
wird nur nach `BRAIN_ROOT`.

**Kosten:** `engine/flush.py` und `engine/compile.py` rufen `claude -p` auf **deinem
Konto** auf, ein Aufruf je Sitzungsende/Kompaktierung beziehungsweise je Tageslog. Alles
andere ist lokal. Sitzungen mit nur einer eigenen Eingabe (typisch `claude -p` in eigenen
Skripten) werden nicht gesichert; wer solche Skripte hat, setzt dort `BRAIN_SKIP_CAPTURE=1`.

**Rechte der Hintergrundläufe:** Das Sichern läuft ohne Werkzeuge (`--tools ""`) in einem
leeren Ordner, die Verdichtung nur mit Read, Write, Edit, Glob und Grep (`--tools`); Bash,
Web und MCP-Server des Nutzers sind in beiden aus. Die Schreibrechte der Verdichtung sind
nicht auf den Brain-Ordner begrenzt, nur ihr Auftrag nennt ihn. Wer das nicht will, nutzt
den Prüfmodus.

## Befehle

| Befehl | Aufgabe |
|---|---|
| `/primer` | Index, offene Entscheidungen, Projekt-Kontext und jüngste Arbeit laden |
| `/diary` | Ertrag der laufenden Sitzung ins Tageslog sichern |
| `/consolidate` | Unverarbeitete Tageslogs zu typisierten Nodes destillieren, Index nachziehen |
| `/daily-summary` | Tagesbericht aus Tageslog, Commits, Compile-Stand und offenen Entscheidungen |
| `/dream` | Refinement über die bestehenden Nodes: Widersprüche, Dubletten, fehlende Kanten, Veraltetes — als Vorschlag, ohne den Graphen anzufassen |
| `/promote` | Einen Node für den gemeinsamen Team-Bestand vorbereiten — Prüfung, Herkunft, PR-Vorschlag; pusht nie |
| `/review` | Vorschläge der Verdichtung im Prüfmodus einzeln annehmen oder verwerfen |
| `/index` | SQLite-Index bauen, aktualisieren, prüfen, löschen (optional, nur Beschleunigung) |

## Umgebungsvariablen

| Variable | Wirkung |
|---|---|
| `BRAIN_ROOT` | **Pflicht.** Die eigene Wurzel, einzige Schreibstelle |
| `BRAIN_ROOTS` | optional. Zusätzliche Wurzeln, nur lesend, getrennt mit `;` (macOS/Linux auch `:`) |
| `BRAIN_SKIP_CAPTURE` | `1` schaltet das Sichern ab |
| `BRAIN_SKIP_COMPILE` | `1` schaltet die automatische Verdichtung ab |
| `BRAIN_KIT_INDEX` | `aus` schaltet den Index-Weg ab (Dateisuche); sonst nutzt der Hook einen vorhandenen, frischen Index |
| `BRAIN_KIT_MCP` | `an`: der SessionStart-Hook startet den lokalen MCP-Dienst. Ohne den Eintrag startet er nie |
| `BRAIN_KIT_MCP_PORT`, `BRAIN_KIT_MCP_LEERLAUF_S` | Port (Standard 47831) und Leerlaufzeit in Sekunden (Standard 8 Stunden) des MCP-Dienstes |
| `BRAIN_KIT_VERDICHTEN` | `direkt` (Standard): Nodes gehen in den Graphen. `pruefen`: Vorschläge nach `_vorschlaege/`, angenommen mit `/review`. Anderer Wert: Fehler |
| `CLAUDE_CODE_SESSIONEND_HOOKS_TIMEOUT_MS` | Einstellung von Claude Code (nicht des Kits); hebt das SessionEnd-Budget von 1,5 s an, etwa auf `15000` |

Der Zustand (`state.json`, `flush.log`, Sperren, gemerkter Interpreter, Auszüge) liegt immer in
`$BRAIN_ROOT/.state/`, unabhängig davon, wer ein Skript startet.

## Aufbau

```
hooks/      hooks.json, py.sh (Wrapper), inject.py, capture.py, compile_trigger.py, linkcheck.py
engine/     flush.py (Sichern), compile.py (Verdichten), markiere.py (Stand von Hand, für /consolidate),
            vorschlag.py (Prüftor, für /review), AGENTS.md (Compiler-Spezifikation)
lib/        brain_graph.py (Suche), index.py (optionaler SQLite-Index), nodekopf.py (Kopfleser),
            mask.py (Maskierung), kitconfig.py, transkript.py (Auszug aus dem Transkript)
scripts/    promote_check.py (Prüfung für /promote), brain_index.py (für /index),
            brain_mcp.py (Dienst starten, stoppen, anbinden)
mcp/        server.py (ein gemeinsamer lokaler MCP-Dienst, nur lesend, nur 127.0.0.1)
commands/   die acht Befehle
```

## Was sie nicht tun

Entscheidungen werden nur vorgeschlagen und in `decisions/_queue.md` gehängt; annehmen darf
ein Mensch. Gelöscht wird nichts — Widerlegtes bekommt einen datierten Marker mit
Gegenbeleg. `/diary` und das automatische Sichern schreiben ausschließlich Rohmaterial,
nie Nodes. Diese Trennung ist der Grund, warum später nachvollziehbar bleibt, woher eine
Aussage kommt.

## Fehlersuche

| Symptom | Ursache |
|---|---|
| Kein Brain-Kontext, keine `.inject-log/` | `BRAIN_ROOT` fehlt, zeigt ins Leere, oder die Sitzung wurde nicht neu gestartet |
| Kein Treffer, obwohl der Node existiert | `check.py` laufen lassen: fehlt der Kopf, ist der Node unsichtbar; fehlen `tags` oder `description`, fehlt die Suchfläche. Der Node gilt nicht mehr (`invalid_at`, `superseded_by`)? Dann wird er nicht eingespielt. Ein Doppelpunkt in der `description` ohne Anführungszeichen stört nur fremde YAML-Leser, nicht diese Suche |
| Tageslogs entstehen nicht | `$BRAIN_ROOT/.state/flush.log` lesen: `nichts zu sichern` heißt, das Modell hielt die Sitzung für belanglos; `FLUSH_ERROR` nennt den Grund (`claude` nicht auf dem `PATH`, Anmeldung, Kontingent), der Auszug bleibt liegen und wird beim nächsten Start erneut versucht. Fehlt jede Zeile: `BRAIN_SKIP_CAPTURE` gesetzt, nur eine eigene Eingabe in der Sitzung, oder der Hook wurde nach 1,5 s abgebrochen |
| Tageslogs entstehen, aber keine Nodes | Die Verdichtung läuft erst in der ersten Sitzung des Folgetags; Fehler stehen in `flush.log` |
| Jeder Wikilink gilt als kaputt | `BRAIN_ROOT` zeigt auf einen falschen Ordner |

## Änderungen

Nach jeder Änderung an diesem Plugin die `version` in
[`.claude-plugin/plugin.json`](.claude-plugin/plugin.json) hochsetzen. `/plugin update`
vergleicht die Version, nicht den Inhalt: Ohne Bump meldet es „already at the latest
version", und der Cache bleibt still veraltet.

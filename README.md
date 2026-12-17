# Brain-Starterkit

Ein Gedächtnis für KI-Assistenten, das aus nichts weiter besteht als Markdown-Dateien
in einem Ordner. Die Dateien sind die einzige Wahrheit. Kein Vektorindex. Ein SQLite-Volltextindex
und ein lokaler MCP-Dienst sind möglich (Stufe 7), aber optional und abgeleitet: Der Index ist aus den
Dateien neu baubar und jederzeit löschbar, der Dienst liest nur und startet nur, wenn du ihn startest.

Das ist kein Konzeptpapier: Befehle und Hooks in diesem Repo sind die, die wir selbst im
Alltag benutzen, nicht für die Weitergabe nachgebaute Fassungen.

## Die Idee in drei Sätzen

Wissen liegt als Ordner voller Markdown-Dateien. Eine Datei ist eine belegte Aussage,
mit YAML-Kopf und `[[wikilinks]]` auf verwandte Dateien. Der Assistent liest daraus
vor jeder Antwort den passenden Ausschnitt.

Der Unterschied zu „Notizen, die eine KI durchsuchen kann": Das Wissen wird nicht
abgerufen, es ist präsent. Mit dem Plugin (Stufe 4) gilt das wörtlich: Ein Hook sucht
vor jedem Prompt (außer sehr kurzen wie „ja“ oder „weiter“) im Graphen und legt die besten Treffer in den Kontext, ob der
Assistent daran denkt nachzuschauen oder nicht. Ohne Plugin, in den Stufen 1 bis 3, ist
es eine Disziplin, die du übst.

## Der schnellste Weg: die KI richtet sich selbst ein

Gib deinem Assistenten diesen Link und bitte ihn darum:

> Lies https://github.com/neurawork-git/brain-starterkit und richte mir das
> hier ein. Frag mich nach dem Ordner, in dem mein Gedächtnis liegen soll,
> und danach, welche Stufe zu meiner Umgebung passt. Erklär mir jeden
> Schritt, bevor du ihn machst.

Das funktioniert in Claude Code, in Cursor, in jedem Assistenten, der eine URL lesen
und Dateien anlegen kann. Er legt den Ordner an, trägt die Einstellungen ein und
sagt dir, was du selbst tun musst — Sitzung neu starten zum Beispiel, das kann er
nicht für dich.

Hat dein Assistent keinen Dateizugriff, etwa im Browser-Chat, dann bitte ihn stattdessen
darum, dir den Systemprompt aus Stufe 1 herauszusuchen und zu erklären. Auch dafür reicht
der Link.

Wenn du lieber selbst Hand anlegst, steht der Weg unten.

## Von Hand loslegen (Claude Code, mit Plugin)

**Voraussetzungen:** Claude Code, angemeldet · Python 3.9 oder neuer, aufrufbar als
`python`, `python3` oder (Windows) `py` · `bash` (unter Windows bringt Git for Windows es
mit) · für das Sichern und Verdichten der Befehl
`claude` auf dem `PATH`. Das Plugin braucht keine weiteren Python-Pakete.

**1. Den Ordner anlegen.**

```bash
git clone https://github.com/neurawork-git/brain-starterkit
cp -r brain-starterkit/vault ~/mein-brain
```

**2. Zwei Einträge in `~/.claude/settings.json`.** Absolute Pfade, **kein `~`**; unter
Windows mit Schrägstrichen (`C:/Users/ich/mein-brain`).

```json
{
  "autoMemoryDirectory": "C:/Pfad/zu/mein-brain",
  "env": { "BRAIN_ROOT": "C:/Pfad/zu/mein-brain" }
}
```

Beide Werte zeigen auf **denselben** Ordner, aber sie tun Verschiedenes:

| Eintrag | Was er bewirkt |
|---|---|
| `autoMemoryDirectory` | Claude Code lädt die `MEMORY.md` aus diesem Ordner in jede Sitzung und legt dort seine eigenen Memory-Notizen ab. Das ist der Index, den der Assistent immer kennt. |
| `env.BRAIN_ROOT` | Sagt den Hooks, wo der Graph liegt: Dort suchen sie, dorthin schreiben sie Tageslogs. **Ohne `BRAIN_ROOT` tun die Hooks nichts** — sie raten keinen Pfad. |

**Hast du schon eine `settings.json`?** Dann ergänze die Einträge dort, statt die Datei zu
ersetzen. Gibt es bereits ein `env`-Objekt, kommt `BRAIN_ROOT` **hinein**; ein zweites
`env` neben dem ersten würde das erste still überschreiben, weil bei doppelten Schlüsseln
in JSON der letzte gewinnt:

```json
{
  "permissions": { "allow": ["Bash(git status)"] },
  "env": {
    "BEREITS_VORHANDEN": "1",
    "BRAIN_ROOT": "C:/Pfad/zu/mein-brain"
  },
  "autoMemoryDirectory": "C:/Pfad/zu/mein-brain"
}
```

**3. Das Plugin installieren.** In Claude Code:

```
/plugin marketplace add https://github.com/neurawork-git/brain-starterkit
/plugin install brain-kit@brain-starterkit
```

Die volle HTTPS-URL ist Absicht: Die Kurzform `neurawork-git/brain-starterkit` klont per
SSH und scheitert ohne hinterlegten SSH-Schlüssel mit `Permission denied (publickey)`.

**4. Sitzung neu starten.** Befehlsliste und Hooks werden beim Start eingelesen.

**5. Prüfen, dass es läuft.** Hooks sterben lautlos: Ein Hook ohne Treffer sieht genau so
aus wie ein toter Hook. Darum einmal nachsehen:

1. `python ~/mein-brain/check.py ~/mein-brain` meldet `0 Befund(e).` (Das Prüfskript liegt
   im kopierten Ordner.)
2. Stell in der neuen Sitzung diese Frage: *„Wieso findet die Suche meinen Node nicht, der
   hat doch keine Links?"* Danach steht unter `~/mein-brain/.inject-log/<datum>.jsonl`
   eine Zeile, deren erster Treffer `jeder-node-braucht-eine-kante` ist. Steht dort nichts:
   `BRAIN_ROOT` fehlt oder zeigt ins Leere, oder die Sitzung wurde nicht neu gestartet.
3. Beende die Sitzung (mit mindestens zwei eigenen Eingaben; ein einzelner `claude -p`-Aufruf
   wird bewusst nicht gesichert). Nach ein bis zwei Minuten steht in
   `~/mein-brain/.state/flush.log` eine Zeile `flush losgelöst gestartet`, danach entweder
   `… Zeichen ins Tageslog` (dann liegt `~/mein-brain/.daily/<datum>.md` vor) oder
   `nichts zu sichern`: Hielt das Modell die Sitzung für belanglos, entsteht **kein**
   Tageslog, und das ist kein Fehler. Eine Fehlerzeile (`FLUSH_ERROR`) nennt den Grund,
   zum Beispiel ein fehlendes `claude`. Der Zustandsordner ist immer `~/mein-brain/.state/`.
   Fehlt auch die erste Zeile, hat Claude Code den Hook beim Sitzungsende abgebrochen
   (Budget 1,5 s); mehr dazu in [Stufe 4](docs/stufe-4-plugin.md).

Nach jedem Pfadwechsel, Umzug und Plugin-Update wiederholen.

### Was das Plugin im Hintergrund tut

| Wann | Was | Modellaufruf |
|---|---|---|
| Vor jedem Prompt (ab acht Zeichen) | Sucht im Graphen, geht eine Kante weiter, spielt die besten fünf **gültigen** Treffer als Einzeiler ein | nein, lokal; bei einigen hundert Nodes unmerklich, bei Tausenden mit Wartezeit (`load_ms` im Protokoll), dort hilft der optionale Index ([Stufe 7](docs/stufe-7-mcp-und-index.md)) |
| Sitzungsende, vor der Kompaktierung | Zieht die neuen Turns, **schwärzt Zugangsdaten**, sichert den Ertrag ins Tageslog | **ja**, ein `claude -p` im Hintergrund |
| Erster Sitzungsstart des Folgetags | Verdichtet unverarbeitete Tageslogs zu typisierten Nodes und pflegt `MEMORY.md` | **ja**, ein `claude -p` je Tageslog |
| Nach Write/Edit im Brain | Meldet tote `[[wikilinks]]` und Markdown-Links | nein |
| Beim Sitzungsstart (nur mit Index) | Zieht einen vorhandenen SQLite-Index nach; legt nie einen an | nein |
| Beim Sitzungsstart (nur mit `BRAIN_KIT_MCP=an`) | Startet den gemeinsamen lokalen MCP-Dienst, falls er nicht läuft | nein |
| Beim Sitzungsstart | Weist darauf hin, wenn `MEMORY.md` länger ist, als Claude Code lädt (200 Zeilen oder 25 KB, je nachdem, was zuerst erreicht ist) | nein |

Die beiden `claude -p`-Aufrufe laufen über dein eigenes Claude-Konto und zählen gegen
dessen Kontingent beziehungsweise Tarif. Abschalten: `BRAIN_SKIP_CAPTURE=1` (kein
Sichern), `BRAIN_SKIP_COMPILE=1` (keine Verdichtung) in `env`, oder
`/plugin disable brain-kit@brain-starterkit`. Wer jedem verdichteten Node selbst zustimmen will,
setzt `BRAIN_KIT_VERDICHTEN=pruefen` und nimmt Vorschläge mit `/review` an. Mehr in
[docs/stufe-4-plugin.md](docs/stufe-4-plugin.md).

Ohne Claude Code funktioniert die unterste Stufe trotzdem: Der Systemprompt in
[docs/stufe-1-konvention.md](docs/stufe-1-konvention.md) macht jedes Web-LLM
mitspielfähig, ganz ohne Dateizugriff.

## Die Stufen

Jede funktioniert allein. Höhere ersetzen die tieferen nicht, sie automatisieren sie.

| Stufe | Umgebung | Text | Ausführbar |
|---|---|---|---|
| **1 — Konvention** | jedes Web-LLM, ohne Dateizugriff | [stufe-1-konvention.md](docs/stufe-1-konvention.md) | Systemprompt zum Kopieren |
| **2 — Vault** | alles mit Dateizugriff, auch Obsidian | [stufe-2-vault.md](docs/stufe-2-vault.md) | [`vault/`](vault/) samt [`check.py`](vault/check.py) |
| **3 — Befehle** | Claude Code | [stufe-3-befehle.md](docs/stufe-3-befehle.md) | [`plugins/brain-kit/`](plugins/brain-kit/): `/primer`, `/diary`, `/consolidate`, `/daily-summary` |
| **4 — Plugin** | Claude Code | [stufe-4-plugin.md](docs/stufe-4-plugin.md) | dasselbe Plugin: die Hooks |
| **5 — Dreaming** | Claude Code | [stufe-5-dreaming.md](docs/stufe-5-dreaming.md) | `/dream` aus demselben Plugin |
| **6 — Team** | Claude Code + gemeinsames Git-Repo | [stufe-6-team.md](docs/stufe-6-team.md) | `/promote` und `BRAIN_ROOTS` |
| **7 — Index und MCP** (optional) | Claude Code und andere Werkzeuge mit MCP über HTTP | [stufe-7-mcp-und-index.md](docs/stufe-7-mcp-und-index.md) | `/index`, `scripts/brain_index.py`, `scripts/brain_mcp.py`; erst bei Tausenden Nodes oder mehreren Werkzeugen |

**Die Regel über allem:** Eine Stufe ist erst sinnvoll, wenn die darunter sitzt. Ein
Hook, der vor jedem Prompt in einen Ordner ohne Konvention greift, injiziert
schneller Unsinn.

Stufe 7 ist keine Pflicht und baut auf nichts Neuem auf: Sie beschleunigt die Suche und öffnet das
Brain für andere Werkzeuge. Bei einem kleinen Brain (einige hundert Nodes) reichen die Indexdatei
`MEMORY.md` und die Dateisuche, und das Kit rät dann von Stufe 7 ab.

Welche Arten von Nodes es gibt und wie sie zusammenhängen, steht in [docs/ontologie.md](docs/ontologie.md).

Fang bei Stufe 1 an, auch wenn du Claude Code hast. Wer die Konvention nicht von
Hand geübt hat, schreibt später Nodes, die niemand wiederfindet.

## Was Claude Code schon selbst kann und was das Kit ergänzt

Claude Code bringt ein eigenes Gedächtnis mit, und es entwickelt sich weiter. **Stand:
Claude Code 2.1.351 vom 16.12.2026, laut Dokumentation** (abgerufen am 17.12.2026). Mehrere
Werkzeugfakten stehen so in der Doku und sind hier nicht am Werkzeug nachgemessen, etwa die
Indexgrenze von `MEMORY.md` und das Feld `modified`. Wo Claude Code einen Baustein schon
liefert, sagt die Tabelle ausdrücklich **„nimm das Eingebaute"**: Das Kit ergänzt nur, was
fehlt. Die neun Bausteine eines Second Brain:

| Baustein | Claude Code selbst | Das Kit ergänzt |
|---|---|---|
| (a) Erfassen am Sitzungsende | teilweise: Transkripte liegen lokal und werden nach 30 Tagen gelöscht ([Sitzungen](https://code.claude.com/docs/en/sessions)); Auto-Memory speichert, was Claude für nützlich hält ([Memory](https://code.claude.com/docs/en/memory)); `SessionEnd` und `PreCompact` bekommen den Transkriptpfad ([Hooks](https://code.claude.com/docs/en/hooks)). **Für die Rohsicherung: nimm das Eingebaute.** | Sichert auf Wunsch jede Sitzung geschwärzt als Tageslog, bevor das Transkript abläuft |
| (b) Verdichten zu einzelnen belegten Aussagen | teilweise: eine Datei je Erinnerung mit Typ und Änderungszeit `modified` ([Memory](https://code.claude.com/docs/en/memory)); Verdichten im Hintergrund („Dreaming") nur über die Managed-Agents-API ([Dreams](https://platform.claude.com/docs/en/managed-agents/dreams)). **Für Einzelnotizen: nimm das Eingebaute.** Ein Feld für die Herkunft je Erinnerung kennt die Doku nicht. | Verdichtung zu typisierten Nodes mit `sources`, `asserted_by` und Prüftor (`/review`) |
| (c) Passendes einspielen vor jedem Prompt | teilweise: ein Index beim Start (die ersten 200 Zeilen oder 25 KB, je nachdem, was zuerst erreicht ist), Themen-Dateien liest Claude bei Bedarf; der `UserPromptSubmit`-Hook ist die Anschlussstelle ([Hooks](https://code.claude.com/docs/en/hooks)). Einen eingebauten Abgleich je Prompt gibt es nicht. | Hook mit lexikalischer Suche, ein Hop entlang der Kanten, nur gültige Treffer |
| (d) Verknüpfen als Graph | nein: Auto-Memory ist ein flacher Index mit einer Datei je Erinnerung ([Memory](https://code.claude.com/docs/en/memory)) | `[[wikilinks]]` im Fließtext, Waisen- und Linkprüfung in `check.py` |
| (e) Ablauf und Widerspruch | teilweise: Änderungszeit je Erinnerung, Hinweis zum Kürzen nahe der Indexgrenze, `/doctor prompt-audit` für Anweisungsdateien ([Changelog](https://code.claude.com/docs/en/changelog)); ein Ablaufdatum gibt es im CLI nicht. **Für die Änderungszeit: nimm das Eingebaute.** | `valid_from`, `invalid_at`, `superseded_by`, `review_after`; Ungültiges wird nicht eingespielt; `check.py --faellig`; Widersprüche über `/dream` |
| (f) Teilen im Team mit Rechten und Herkunft | im CLI nur über eingecheckte Dateien (CLAUDE.md, Regeln, Subagenten-Gedächtnis `project`, [Sub-Agents](https://code.claude.com/docs/en/sub-agents)); geteiltes Gedächtnis gibt es in Claude Tag (Slack) und als Memory Store in der API ([Memory Stores](https://platform.claude.com/docs/en/managed-agents/memory)); einen Freigabeweg vom persönlichen in den gemeinsamen Bestand kennt die Doku für Erinnerungen nicht | geprüfte Nodes per Pull Request (`/promote`), `reviewed_by`/`reviewed_at`, `BRAIN_ROOTS` zum Lesen |
| (g) Mitnehmen zu anderem Werkzeug oder Modell | teilweise: alles sind Markdown-Dateien; Claude Code liest `AGENTS.md`; claude.ai exportiert Erinnerungen als Klartext. **Für das Dateiformat: nimm das Eingebaute.** Das `MEMORY.md`-Format liest kein anderes Werkzeug von selbst. | nichts Eigenes nötig: Der Graph ist schlichtes Markdown mit YAML-Kopf |
| (h) Schnelle Suche bei tausenden Nodes | nein: Claude Code durchsucht Dateien per Werkzeug (grep/Glob) und lädt den `MEMORY.md`-Index; einen Index über eigene Markdown-Nodes mit Rangfolge liefert es nicht ([Memory](https://code.claude.com/docs/en/memory)) | optionaler SQLite-FTS5-Index (`/index`), gleiche Rangfolge wie die Dateisuche, abgeleitet und löschbar; erst ab einigen tausend Nodes spürbar (Zahlen in [Stufe 7](docs/stufe-7-mcp-und-index.md)) |
| (i) Zugriff aus anderen Werkzeugen oder mehreren Sitzungen gleichzeitig | teilweise: Claude Code spricht MCP über HTTP und kann Server je Projekt eintragen ([MCP](https://code.claude.com/docs/en/mcp)); ein fertiger Zugang zu eigenen Markdown-Nodes ist nicht dabei. **Für fremde Dienste: nimm das Eingebaute.** | ein einziger lokaler, nur lesender MCP-Dienst für alle Sitzungen (`brain_mcp.py`), nur 127.0.0.1, mit Token, Opt-in |

**Offene Frage: Einspielen vor jedem Prompt.** Claude Code lädt beim Start den Index (die ersten 200 Zeilen oder 25 KB der `MEMORY.md`, laut [Memory-Doku](https://code.claude.com/docs/en/memory)) und liest Themendateien bei Bedarf selbst. Das Kit legt zusätzlich per Hook vor jedem Prompt wenige passende Knoten dazu. Ob das mit Modellen, die zuverlässig selbst nachschlagen, nötig bleibt, ist offen; wir machen es bisher so. Abschalten: `BRAIN_KIT_EINSPIELEN=aus` (auch `0`, `nein`, `off`, `false`) in der Umgebung oder im `env`-Block der Einstellungen; Erfassen und Verdichten laufen weiter.

Wann du das Kit gar nicht brauchst und was es sonst noch gibt:
[docs/markt-und-alternativen.md](docs/markt-und-alternativen.md).

## Ordner

- `docs/` — die sieben Stufentexte und [`markt-und-alternativen.md`](docs/markt-und-alternativen.md)
- `vault/` — Ordnerskelett, Vorlage, neun Beispiel-Nodes, Prüfskript `check.py`,
  `.gitignore` für Rohmaterial
- `plugins/brain-kit/` — das Plugin: `hooks/` (Einspielen, Sichern, Verdichten starten,
  Linkprüfung), `engine/` (Hintergrundläufe und Compiler-Spezifikation), `lib/` (Suche,
  Kopfleser, Maskierung, Index), `mcp/` (der lokale MCP-Dienst), `commands/` (acht Befehle), `scripts/`
- `beispiele/` — der Compiler-Prompt erklärt, echte Nutzer-Prompts mit dem Node, den sie
  treffen sollten, und die Goldset-Vorlage
- `scripts/scrub-check.sh` — prüft vor einem Push, dass keine eigenen Namen oder
  Zugangsdaten im Baum (Inhalt und Dateinamen) stehen; mit `--historie` auch im Verlauf. Die
  Begriffe kommen aus `.scrub-terms` (nicht eingecheckt, sonst `$BRAIN_ROOT/.scrub-terms`),
  aus `-f <datei>` oder als Argumente, damit die Liste selbst nichts verrät.
- `scripts/inject_bench.py` — misst Recall@5 und MRR des Einspiel-Hooks gegen ein Goldset in drei Wegen
  nebeneinander (reine grep-Basislinie, Dateisuche, SQLite-Index); `--gate` verlangt, dass die Suche
  die Basislinie schlägt und der Index sie nicht unterschreitet
- `scripts/index_bench.py` — misst Laden und Suchen mit und ohne Index an einem erzeugten Testvault
  (Standard 2.000 und 10.000 Nodes im Systemtemp)
- `tests/` — pytest-Suite, läuft in CI auf Linux, Windows und macOS (Python 3.9 und 3.12)

```bash
python -m pip install pytest
python -m pytest
```

## Was hier nicht drin ist

Unsere Orchestrierung für Dreaming. Bei uns verteilt der Refinement-Lauf die Rollen auf
mehrere Agenten; `/dream` macht dasselbe der Reihe nach in einer Sitzung. Ebenso fehlen
Schreibwerkzeuge im MCP-Dienst (er liest nur), Traversierung über mehr als zwei Schritte und die
Pflege der `CLAUDE.md` einzelner Repos: Das Plugin braucht das nicht, und es würde Abhängigkeiten
(`uv`, das MCP-SDK) mitbringen, die dieses Kit bewusst nicht hat. Den MCP-Dienst gibt es, aber nur
in der Standardbibliothek, als EIN gemeinsamer lokaler Dienst und nie als Prozess je Sitzung.

## Lizenz

Apache License 2.0, siehe [LICENSE](LICENSE).

## Herkunft

Entstanden bei [Neurawork](https://neurawork.ai) im täglichen Betrieb. Die Zahlen in
den Texten sind an einem gewachsenen Graphen gemessen, nicht geschätzt.

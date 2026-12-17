# Stufe 4 — Das Plugin

> **Ausführbar hier:** dasselbe Plugin wie in Stufe 3,
> [`plugins/brain-kit/`](../plugins/brain-kit/), Version 1.2.2. Die Automatik steckt in
> seinen Hooks: [`hooks/`](../plugins/brain-kit/hooks/) startet sie,
> [`engine/`](../plugins/brain-kit/engine/) leistet die Hintergrundarbeit,
> [`lib/`](../plugins/brain-kit/lib/) enthält Suche und Maskierung. Nur Python-Standardbibliothek,
> keine Embeddings. Ein SQLite-Index und ein lokaler MCP-Dienst sind optional ([Stufe 7](stufe-7-mcp-und-index.md)).

Ab hier ist Erinnern keine Disziplinfrage mehr. Die Umgebung selbst holt vor jedem
Prompt den passenden Ausschnitt des Graphen und legt ihn in den Kontext, und sie
greift am Sitzungsende das Rohmaterial für neue Nodes ab. Beides passiert ohne
Zutun und ohne dass du es formulieren musst.

Der Lauf verarbeitet **neues** Rohmaterial. Das Nachbereiten des **bestehenden**
Graphen ist ein eigener Lauf — siehe [Stufe 5](stufe-5-dreaming.md).

Nur für Claude Code — die Mechanik heißt Hooks, und andere Umgebungen haben sie
nicht in dieser Form.

## Die fünf Hooks

| Wann | Auslöser | Was passiert | Modellaufruf |
|---|---|---|---|
| Vor jedem Prompt (ab acht Zeichen) | `UserPromptSubmit` | Lexikalische Suche im Graphen, ein Hop entlang der Kanten, kompakter Block mit den besten fünf Treffern als zusätzlicher Kontext | nein |
| Beim Sitzungsende | `SessionEnd` | Der Hook reicht das Transkript sofort an einen losgelösten Hintergrundlauf weiter, der den Auszug zieht, schwärzt und das Behaltenswerte ans Tageslog hängt (ab zwei Eingaben von dir; ein einzelner `claude -p`-Aufruf zählt nicht) | **ja**, ein `claude -p` im Hintergrund |
| Vor jeder Kompaktierung | `PreCompact` | derselbe Auszug, ab fünf neuen Turns, hier schon im Hook | **ja**, ein `claude -p` im Hintergrund |
| Beim ersten Sitzungsstart des Folgetags | `SessionStart` | Ist ein früheres Tageslog unverarbeitet, startet losgelöst die Verdichtung zu typisierten Nodes und Indexzeilen. Nebenbei (ohne Modell): zieht einen vorhandenen SQLite-Index nach und startet mit `BRAIN_KIT_MCP=an` den lokalen MCP-Dienst ([Stufe 7](stufe-7-mcp-und-index.md)) | **ja**, ein `claude -p` je Tageslog |
| Nach jedem Write/Edit im Brain | `PostToolUse` | Meldet tote `[[wikilinks]]` und Markdown-Links in der eben geschriebenen Datei | nein |

**SessionEnd hat ein festes Zeitbudget.** Claude Code gibt diesem Hook 1,5 Sekunden, und ein
`timeout` in der Hook-Konfiguration eines Plugins hebt das nicht an
([Hook-Doku](https://code.claude.com/docs/en/hooks)). Darum tut `capture.py end` nur das
Nötigste und startet `flush.py` losgelöst; Lesen, Schwärzen und der Modellaufruf laufen im
Hintergrund. Ein langsamer Python-Starter (unter Windows `python3` über pyenv-win) kostet
trotzdem Zeit: Der Wrapper `py.sh` merkt sich darum den gefundenen Interpreter in
`$BRAIN_ROOT/.state/python`. Wer sicher gehen will, hebt das Budget in `settings.json` an:
`"env": { "CLAUDE_CODE_SESSIONEND_HOOKS_TIMEOUT_MS": "15000" }`.

Je Sitzung merkt sich das Kit, bis zu welchem Turn gesichert ist (`.state/captured.json`).
Nach `/compact` und gleich darauf `/exit`, oder nach `claude --resume` mit einer Rückfrage,
wird nur der neue Teil gesichert, nicht dieselben dreißig Turns noch einmal.

Der wichtigste der Hooks ist `PreCompact`. Er feuert, *bevor* die Umgebung den vollen
Kontext zusammenfasst und verwirft — sonst wäre genau das Detail weg, das den späteren
Node trägt.

## Was Geld kostet und was nicht

**Das Einspielen ist lokal und kostenlos:** reine Dateisuche, kein Modell, kein Netz.

**Das Sichern und das Verdichten rufen im Hintergrund `claude -p` auf**, den
Kommandozeilen-Modus von Claude Code, und zwar mit **deinem eigenen Konto**. Jeder dieser
Aufrufe zählt gegen dein Kontingent beziehungsweise deinen Tarif:

- ein Aufruf je Sitzungsende und je Kompaktierung (Sichern, ohne Werkzeuge),
- ein Aufruf je unverarbeitetem Tageslog (Verdichten, mit Lese- und Schreibzugriff auf den
  Brain-Ordner).

Zahlen nennen wir bewusst nicht: Sie hängen an deinem Tarif, an der Sitzungslänge und an
der Größe deines Graphen. Wer vorher wissen will, was ein Lauf tun würde:

```bash
BRAIN_ROOT=C:/Pfad/zu/mein-brain python <plugin>/engine/compile.py --dry-run
```

`<plugin>` ist der Plugin-Ordner. Im Terminal gibt es dafür keine Variable (`${CLAUDE_PLUGIN_ROOT}` gilt nur in
Hooks und in Plugin-Befehlen, nicht im Bash-Werkzeug oder in deinem Terminal); du findest ihn unter
`~/.claude/plugins/cache/<marketplace>/brain-kit/<version>/`, den genauen Pfad nennt `installPath` in
`~/.claude/plugins/installed_plugins.json` ([Doku](https://code.claude.com/docs/en/plugins/loading#find-plugins-on-disk)).
Aus einem Klon dieses Repos ist es `plugins/brain-kit/`. Der Stand
(`state.json`, `flush.log`, Sperren) liegt immer in `$BRAIN_ROOT/.state/`, egal ob ein Hook oder
du im Terminal den Lauf startest: Ein Handaufruf sieht dieselben verdichteten Logs wie der
Hook. Ohne `--dry-run` verdichtet er jedes offene Log, je Log ein bezahlter `claude -p`.

Abschalten, je nachdem, was du willst:

| Einstellung in `env` | Wirkung |
|---|---|
| `BRAIN_SKIP_CAPTURE=1` | kein Sichern am Sitzungsende und vor der Kompaktierung |
| `BRAIN_SKIP_COMPILE=1` | keine automatische Verdichtung und kein Nachholen liegengebliebener Auszüge (`/consolidate` geht weiter von Hand) |
| `BRAIN_KIT_INDEX=aus` | der Hook sucht immer in den Dateien, auch wenn ein SQLite-Index existiert ([Stufe 7](stufe-7-mcp-und-index.md)) |
| `/plugin disable brain-kit@brain-starterkit` | alles aus, auch das Einspielen |

## Wann verdichtet wird

**Beim ersten Sitzungsstart des Folgetags**, nicht nachts, nicht nach einer Uhrzeit. Das
heutige Tageslog bleibt ausgenommen, weil noch daran angehängt wird; jedes frühere Log,
dessen Inhalt sich seit der letzten Verdichtung geändert hat, ist Rückstand und wird
nachgeholt, auch wenn du drei Tage nicht gearbeitet hast. Der Hook selbst ist ein
Dateivergleich plus ein losgelöster Start und kostet Millisekunden. Die Sperre
(`compile.lock`) wird atomar angelegt, `compile.py` frischt sie je Log auf: Zwei Sitzungen, die
am selben Morgen gleichzeitig starten, bekommen nicht beide den Lauf. Scheitern Logs, pausiert
der Auslöser vier Stunden. Dieselbe Buchführung benutzt `/consolidate` (über `engine/markiere.py`):
Was du von Hand verdichtest, holt der Hintergrundlauf nicht noch einmal nach.

Scheitert das Sichern einer Sitzung (Kontingent erschöpft, Netz weg, Anmeldung abgelaufen),
bleibt der geschwärzte Auszug in `.state/` liegen; der nächste Sitzungsstart versucht es erneut
(höchstens drei Auszüge je Start, nicht älter als sieben Tage).

## Prüftor für die Verdichtung

Standard ist `direkt`: Die Verdichtung schreibt neue Nodes in den Graphen. Wer jedem Node vorher
selbst zustimmen will, setzt in `env`:

```json
{ "env": { "BRAIN_KIT_VERDICHTEN": "pruefen" } }
```

Dann schreibt der Lauf (automatisch wie `/consolidate`) **nichts** in den Graphen und nichts nach
`MEMORY.md`, sondern je Node einen Vorschlag nach `$BRAIN_ROOT/_vorschlaege/<slug>/`: die
vollständige Datei plus eine kurze `PRUEFUNG.md` (Quelle, Art, Begründung, Konfidenz, Indexzeile).
Suche, Einspielen, Linkprüfung und `check.py` überspringen den Ordner. `/review` zeigt die
Vorschläge einzeln und nimmt sie an (der Node wandert in den Typ-Ordner, bei einer Änderung bleibt
die alte Fassung unter `_vorschlaege/_angenommen/` erhalten) oder verwirft sie (nach
`_vorschlaege/_verworfen/`). Ein Node mit Zugangsmuster oder Sperrbegriff wird nicht angenommen.
`BRAIN_KIT_VERDICHTEN` mit einem anderen Wert als `direkt` oder `pruefen` bricht den Lauf mit einer
Meldung in `flush.log` ab, statt zu raten. Der Preis des Prüftors: Wissen wirkt erst, wenn du
`/review` ausgeführt hast.

Wer nie arbeitet, bekommt keine Verdichtung, und wer abends nichts mehr startet, bekommt
sie am nächsten Arbeitstag. Das ist gewollt: Die Verdichtung hängt an Aktivität, nicht an
einer Uhr.

## Zwei Fehler aus dem eigenen Betrieb, die du dir sparen kannst

- **Nicht per Uhrzeit auslösen.** Eine frühere Version feuerte nur, wenn eine Sitzung nach
  18:00 endete, und schaute nur auf heute. Frühere Sitzungen lösten nie aus, verpasste
  Tage kamen nie wieder dran. Der Ordner lief still voll, während jeder Hook gesund
  aussah. Richtig ist aktivitätsgetriggert plus Rückstandsprüfung.
- **Nicht synchron zum Prompt-Hook laufen lassen.** Die Verdichtung schreibt Index und
  Nodes; läuft sie, während der Einspiel-Hook liest, reißt dessen Zeitschranke. Das sieht
  aus wie ein langsames Skript und ist ein Terminierungsproblem. Losgelöst starten löst es,
  eine höhere Zeitschranke nicht.

## Was die Hooks nie tun

- **Eine Sitzung blockieren.** Jeder Hook endet mit Exit 0, auch bei Fehlern, fehlendem
  Python oder kaputter Eingabe. Ein Gedächtnis-Helfer darf keinen Turn kosten. Ohne
  `BRAIN_ROOT` startet der Wrapper nicht einmal Python.
- **Ohne `BRAIN_ROOT` etwas tun.** Ist die Variable nicht gesetzt oder zeigt sie auf keinen
  Ordner, schweigen alle Hooks. Es gibt keinen Standardpfad: Ein geratener Pfad schickte
  Mitschriften in den Plugin-Cache, wo sie beim nächsten Update verschwinden.
- **Sich selbst auslösen.** Die `claude -p`-Kindprozesse tragen `BRAIN_KIT_CHILD`; die
  Hooks beenden sich sofort, wenn sie das sehen.
- **In Team-Bestände schreiben.** Geschrieben wird ausschließlich nach `BRAIN_ROOT`
  ([Stufe 6](stufe-6-team.md)).

## Zugangsdaten im Tageslog

Das Tageslog ist Rohmaterial aus Sitzungen, und Sitzungen enthalten manchmal Schlüssel.
Darum läuft jeder Turn **vor** dem Kürzen und Schreiben durch eine Maskierung
([`lib/mask.py`](../plugins/brain-kit/lib/mask.py)), und die Antwort des Modells noch einmal
**nach** dem Sichern:

- gängige Schlüsselformen (`sk-…`, `ghp_…`, `github_pat_…`, `glpat-…`, `AKIA…`, Slack-, Google-
  und Azure-Schlüssel, JWT), `Bearer`- und `Basic`-Token, private Schlüsselblöcke, Zugang in URLs
  (auch ohne Nutzer, auch mit `@` im Passwort), CLI-Formen (`--password`, `mysql -p…`) und
  Zuweisungen wie `password=…`, `DB_PASS=…`, `STRIPE_KEY=…`, „Das Passwort ist …“, dazu lange <!-- scrub-ok -->
  Base64-Folgen nach `=` oder `:` werden zu `[geheim]`;
- optional eine Sperrliste `$BRAIN_ROOT/.scrub-terms` (UTF-8 oder UTF-16, eine Zeile je Begriff,
  `#` für Kommentare). Jeder Begriff wird ohne Beachtung der Groß-/Kleinschreibung zu
  `[gesperrt]`; Leerzeichen, Bindestrich und Unterstrich im Begriff gelten als austauschbar.
  Begriffe unter fünf Zeichen treffen nur als ganzes Wort, längere auch in Zusammensetzungen.
  Eine Liste, die sich nicht als Text lesen lässt, ist ein Fehler: Das Sichern bricht dann ab
  und schreibt es nach `flush.log`, statt ohne Liste weiterzumachen.
  Nutze sie für Kunden-, Personen- und Projektnamen, die nie in einem Log stehen sollen.

Das ist ein Netz mit Maschen, kein Beweis: Ein Geheimnis in ungewöhnlicher Form rutscht
durch. Das Sichern selbst läuft ohne Werkzeuge (`claude -p --tools ""`) in einem leeren
Arbeitsordner, die Verdichtung mit dem Werkzeugsatz Read/Write/Edit/Glob/Grep (`--tools`; Bash
und WebFetch sind weg); den Pfad der Schreibzugriffe begrenzt das nicht auf den Brain-Ordner,
nur der Auftrag tut es. Deshalb liegen Tageslogs in der `.gitignore` des Vaults und gehören nicht in ein
Repo, und deshalb verbietet die Compiler-Spezifikation Zugangswerte in Nodes ausdrücklich.

## Installation

Vollständig im [README](../README.md#von-hand-loslegen-claude-code-mit-plugin): Ordner
anlegen, zwei Einträge in `settings.json` (`autoMemoryDirectory` und `BRAIN_ROOT`, mit
bestehenden Einträgen zusammenführen), Plugin über die volle HTTPS-URL installieren,
Sitzung neu starten, prüfen.

Der Prüfschritt ist nicht optional. **Hooks sterben lautlos** — ein Hook ohne Treffer
sieht exakt aus wie ein toter Hook. In `settings.json` stehen absolute Pfade,
**kein `~`**. Die Hooks dieses Plugins lösen eine Tilde in `BRAIN_ROOT` zwar selbst auf,
aber beide Einträge sollen denselben Ordner meinen, und ein Pfad, der in einem der beiden
ins Leere zeigt, bleibt ohne Fehlermeldung: Die Suche läuft leer, die Linkprüfung findet
kein Ziel.

Aufruf der Hooks: `bash "${CLAUDE_PLUGIN_ROOT}/hooks/py.sh" <skript>`. Der kleine Wrapper
sucht das erste funktionierende `python`, `python3` oder `py` (ein Platzhalter-`python3`
des Microsoft Store zählt nicht) und läuft damit unter Windows (Git Bash), macOS und Linux.
Findet er keins, endet er still mit Exit 0.

## Die Grenzen, ehrlich

**Offene Frage: Einspielen vor jedem Prompt.** Claude Code lädt beim Start den Index (die ersten 200 Zeilen oder 25 KB der `MEMORY.md`, laut [Memory-Doku](https://code.claude.com/docs/en/memory)) und liest Themendateien bei Bedarf selbst. Das Kit legt zusätzlich per Hook vor jedem Prompt wenige passende Knoten dazu. Ob das mit Modellen, die zuverlässig selbst nachschlagen, nötig bleibt, ist offen; wir machen es bisher so. Abschalten: `BRAIN_KIT_EINSPIELEN=aus` (auch `0`, `nein`, `off`, `false`) in der Umgebung oder im `env`-Block der Einstellungen; Erfassen und Verdichten laufen weiter.

- **Die Injektion ist lexikalisch, nicht semantisch.** Sie findet, was wörtlich
  passt, plus einen Hop. Ein Node, dessen `description` und `tags` die Wörter nicht
  enthalten, die du tippst, wird nicht injiziert. Deshalb sind diese beiden Felder die
  eigentliche Qualitätsarbeit am ganzen Verfahren.
- **Der injizierte Block ist unsichtbar.** Er geht als Zusatzkontext an das Modell
  und erscheint nie im Terminal. Darum protokolliert der Hook nach
  `$BRAIN_ROOT/.inject-log/<datum>.jsonl`: die Treffer und die Suchbegriffe, die einen Node
  getroffen haben (nie den Prompt, nie seine übrigen Wörter), dazu `load_ms` und `search_ms`. Und
  darum gibt es [`scripts/inject_bench.py`](../scripts/inject_bench.py), das die Trefferquote
  gegen ein [Goldset](../beispiele/goldset-vorlage.md) misst. Was man nicht misst, verfällt.
- **„Vor jedem Prompt" heißt: ab acht Zeichen.** Kürzere Eingaben („ja", „weiter", „mach") lösen
  keine Suche aus, und in den Kindprozessen des Kits (`claude -p` für Sichern und Verdichten) ist
  der Hook aus. Sonst nichts: Jeder andere Prompt wird gesucht, auch wenn am Ende nichts passt.
- **Das Budget ist fest.** Injiziert werden die besten fünf Treffer. Der Hebel ist
  nicht „mehr injizieren", sondern die Rangfolge: bessere `description`, gesetzte
  `tags`, gezogene Kanten.
- **Automatisch destillierte Nodes sind Vorschläge.** Entscheidungen gehören in
  eine Warteschlange, die ein Mensch abnimmt. Ein Agent, der seine eigenen
  Entscheidungen als Wissen festschreibt, baut sich seine Bestätigung selbst.
- **Abgelaufenes wird nicht eingespielt, aber nie gelöscht.** Nodes mit `invalid_at`,
  `superseded_by` oder künftigem `valid_from` ([Stufe 2](stufe-2-vault.md#lebensdauer-optional))
  bleiben im Graphen und per Suche auffindbar; der Hook spielt sie nicht ein und ersetzt einen
  abgelösten Node durch seinen Nachfolger.
- **Das Lesen kostet mit der Größe.** Der Hook liest alle Dateien bei jedem Prompt neu (kein
  Index-Cache; der optionale SQLite-Index aus [Stufe 7](stufe-7-mcp-und-index.md) ist genau dieser Cache). Bei einigen hundert Nodes ist das unmerklich; bei Tausenden liegt es im Bereich
  einer halben Sekunde bis mehrerer Sekunden, je nach Dateisystem und Virenscanner. `load_ms` im
  Protokoll zeigt es. Nach fünf Sekunden Lesezeit bricht der Hook das Laden ab und arbeitet mit
  dem, was da ist (`"unvollstaendig": true` im Protokoll). Mit dem optionalen Index aus [Stufe 7](stufe-7-mcp-und-index.md) entfällt das Einlesen; gemessene Zahlen stehen dort.
- **Fehler stehen in einer Logdatei, nicht im Terminal.** `$BRAIN_ROOT/.state/flush.log`.
  Entstehen Tageslogs, aber keine Nodes: Die Verdichtung läuft erst in der ersten Sitzung des
  Folgetags, ein Fehler steht dort. Ein Sichern, das das Modell als belanglos einstuft, legt
  kein Tageslog an und schreibt `nichts zu sichern` ins Log.
- **Die Indexdatei hat eine Obergrenze.** Claude Code lädt von `MEMORY.md` nur die ersten 200
  Zeilen oder 25 KB ([Doku](https://code.claude.com/docs/en/memory)). Ist sie länger, meldet
  `check.py` das, und der SessionStart-Hook weist im Kontext der Sitzung darauf hin.

## Wann sich Stufe 4 lohnt

Ab etwa hundert Nodes und mehreren Sitzungen pro Tag. Darunter ist der Vault klein
genug, dass die Befehle aus [Stufe 3](stufe-3-befehle.md) ihn zuverlässig überblicken,
und der Aufwand zahlt sich nicht aus. Der Weg im README installiert das Plugin schon auf dem
Beispiel-Vault, damit du den Prüfschritt einmal siehst; wer die Kosten der Hintergrundläufe
noch nicht will, setzt `BRAIN_SKIP_CAPTURE=1` und `BRAIN_SKIP_COMPILE=1`.

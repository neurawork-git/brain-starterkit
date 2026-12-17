# Stufe 7 — Index und MCP (optional)

> **Ausführbar hier:** dasselbe Plugin, Version 1.2.2. Der Index steckt in
> [`lib/index.py`](../plugins/brain-kit/lib/index.py) und wird mit `/index` oder
> [`scripts/brain_index.py`](../plugins/brain-kit/scripts/brain_index.py) verwaltet; der Dienst liegt in
> [`mcp/server.py`](../plugins/brain-kit/mcp/server.py) und wird mit
> [`scripts/brain_mcp.py`](../plugins/brain-kit/scripts/brain_mcp.py) gesteuert. Nur Python-Standardbibliothek
> (`sqlite3`, `http.server`). Beides ist **abgeleitet und optional**: Die Markdown-Dateien bleiben die
> einzige Wahrheit.

Stufe 7 baut auf nichts Neuem auf. Sie macht zwei Dinge schneller oder breiter, die ohne sie auch
funktionieren: das Suchen bei sehr vielen Nodes und den Zugriff aus anderen Werkzeugen.

## Wann du das nicht brauchst

Bei einem kleinen Brain, also bis zu einigen hundert Nodes, reichen die Indexdatei `MEMORY.md` und die
Dateisuche des Hooks. Der Hook liest dann alle Dateien in Zehntelsekunden, und jedes zusätzliche Teil
(eine Datenbankdatei, ein laufender Prozess, ein Token) ist ein Teil mehr, das kaputtgehen kann.

- **Der Index lohnt sich**, wenn `load_ms` in `.inject-log/` regelmäßig im Bereich von Sekunden liegt, also
  bei einigen tausend Nodes, auf einem langsamen Dateisystem oder hinter einem Virenscanner, der jede Datei
  anfasst. Die Messung unten zeigt, wo die Grenze auf einer Maschine lag.
- **Der MCP-Dienst lohnt sich**, wenn ein anderes Werkzeug als Claude Code auf das Brain zugreifen soll, oder
  wenn mehrere Werkzeuge und Sitzungen gleichzeitig gezielt nachschlagen sollen (`brain_get`,
  `brain_neighbors`), statt nur die eingespielten Einzeiler des Hooks zu sehen. Claude Code selbst liest
  die Dateien auch ohne den Dienst, mit seinen eigenen Werkzeugen.

Fehlt beides, lass Stufe 7 aus. Das Kit ist so gebaut, dass nichts davon fehlt, wenn du es nicht benutzt.

## Der Index

**Grundsatz:** Der Index liegt unter `$BRAIN_ROOT/.index/brain.sqlite` (steht in `vault/.gitignore`; zusätzlich legt der Ordner beim Bauen eine eigene `.gitignore` mit `*` an, damit auch ein älterer Vault ohne diese Zeile nichts davon ins Git nimmt), enthält
nichts, was nicht in den Dateien steht, ist jederzeit löschbar und wird aus den Dateien neu gebaut. Ein
gelöschter oder defekter Index kostet nur Zeit, nie Wissen.

```
/index bauen          # löscht und baut neu              (oder: python scripts/brain_index.py bauen)
/index aktualisieren  # nur Geändertes
/index                # Status: Größe, Nodes, ob er frisch ist
/index pruefen        # Index gegen Dateien, Exit 1 bei Abweichung
/index loeschen       # nur .index/, nie eine Markdown-Datei
python vault/check.py ~/mein-brain --index     # dieselbe Prüfung ohne das Plugin
```

**Aufbau.** `nodes` (Slug, Wurzel, Pfad, Typ, Titel, Beschreibung, Tags, `valid_from`, `invalid_at`,
`superseded_by`, `reviewed_at`, Änderungszeit, Größe, dazu die Felder, die die Suche braucht), `kanten`
(`von`, `nach`: die Wikilinks) und eine FTS5-Tabelle über Titel (mit Slug), Beschreibung, Tags und Text.
Tokenizer `unicode61` mit `remove_diacritics`, `bm25` mit Feldgewichten (Titel, Tags 3, Beschreibung 1, Text 0,4:
dieselben Größenordnungen wie die Dateisuche). Text und Suchbegriffe laufen durch dieselbe Faltung wie die
Dateisuche (ä wird ae, ß wird ss), weil Slugs ASCII sind und Prompts echte Umlaute tragen.

**Inkrementell.** Beim Aktualisieren werden nur Dateien neu gelesen, deren Änderungszeit (`mtime_ns`) oder
Größe von der Zeile abweicht; entfernte Dateien fliegen raus. Mehrere Wurzeln (`BRAIN_ROOTS`) stehen im
selben Index; ändert sich die Liste, wird neu gebaut. Der Dateiname einer früheren Wurzel verdeckt denselben
Namen in einer späteren, wie in der Dateisuche.

**Wie der Hook ihn benutzt.** Vor jedem Prompt gleicht der Hook den Index mit den Dateien ab (ein Verzeichnisdurchlauf, ohne Dateien zu lesen), liest nur Geändertes nach und sucht dann in FTS5. Gültigkeit zuerst,
Typ-Malus und Nachbarn bleiben: Die Bewertung ist dieselbe Funktion wie in der Dateisuche
(`brain_graph.gewicht`/`bewerte`), nur die Vorauswahl kommt aus dem Index. Er legt nie einen Index an; das
tun `/index bauen` und niemand sonst. Der SessionStart-Hook zieht einen **vorhandenen** Index nach, ohne
Modellaufruf.

**Rückfall.** Fehlt FTS5 in der SQLite-Fassung, ist die Datei defekt, ist der Index nicht frisch (die
Aktualisierung wurde nicht in zwei Sekunden fertig) oder steht `BRAIN_KIT_INDEX=aus` in `env`, sucht der Hook in
den Dateien, wie ohne Index. Der Grund steht als `rueckfall` im Protokoll `.inject-log/` und in
`.state/flush.log`; im Hook-Ergebnis merkst du nichts. `brain_index.py aktualisieren` baut eine defekte Datei von
selbst neu.

**Gleichzeitig arbeiten.** WAL und `busy_timeout`: Leser blockieren nie, Schreiber warten höchstens ein paar
Sekunden. Ein Lesevorgang sieht einen Stand der Datenbank, auch wenn ein anderer Prozess gerade schreibt.

**Grenzen.**

- Lege `.index/` nicht in einen Cloud-Sync- oder Netzlaufwerk-Ordner, den mehrere Rechner gleichzeitig
  beschreiben: WAL braucht gemeinsamen Speicher auf einem Rechner. Ein Index je Rechner ist richtig; die
  Dateien synchronisierst du, den Index nicht.
- Treffen mehr als 4000 Nodes einen Begriff, entscheidet `bm25` über die Vorauswahl; die Rangfolge kann dann
  von der Dateisuche abweichen (Messung unten).
- Kein Vektorindex. Die Suche bleibt lexikalisch.

### Messung

Gemessen mit [`scripts/index_bench.py`](../scripts/index_bench.py) an einem **erzeugten** Testvault im Systemtemp
(erfundene Wörter, vier bis acht Tags je Node, rund 200 Wörter Text, drei Wikilinks), Median über 20 Anfragen
und fünf Hook-Aufrufe. Eine Maschine (Windows 11, Python 3.13, SQLite 3.50, mit Virenscanner), keine Zusage für
deine.

| Messwert (Median) | 2.000 Nodes | 10.000 Nodes |
|---|---|---|
| Dateisuche: alle Dateien laden, frisch geschrieben | 17,7 s | 90,5 s |
| Dateisuche: alle Dateien laden, im Cache | 0,37 s | 13,5 s (frühere Läufe: 2,2 s und 2,5 s) |
| Dateisuche: eine Suche, Graph im Speicher | 24 ms | 122 ms |
| Index: einmal bauen | 0,7 s | 4,5 s |
| Index: Größe der Datei | 7,9 MB | 37,6 MB |
| Index: Abgleich mit den Dateien, nichts geändert | 13 ms | 139 ms |
| Index: öffnen | 4 ms | 20 ms |
| Index: eine Suche | 25 ms | 192 ms |
| Gleiche Top 5 wie die Dateisuche | 20 von 20 | 17 von 20 |
| **Hook gesamt, ohne Index** | **462 ms** | **2.135 ms** |
| **Hook gesamt, mit Index** | **106 ms** | **255 ms** |

Der Ausreißer „im Cache" bei 10.000 Nodes (13,5 s statt rund 2,3 s) kam von Hintergrundlast des Rechners; er zeigt,
wie stark die Dateisuche an Dateisystem und Virenscanner hängt und der Index nicht. Wiederholbar mit
`python scripts/index_bench.py` (mehrere Minuten Laufzeit auf dieser Maschine, fast alles davon das Schreiben und
Einlesen der frisch erzeugten Dateien).

Lesehilfe:

- **Laden, frisch geschrieben** liest Dateien, die gerade erst entstanden sind: Der Virenscanner prüft sie
  beim ersten Lesen. Das ist der Grund für die großen Zahlen und trifft dich bei einem Brain, das wächst
  oder per Sync Dateien neu anlegt, nicht bei jedem Prompt.
- **Laden, im Cache** ist der Fall, den der Hook im Alltag meist erlebt.
- **Hook gesamt** ist die Wanduhrzeit eines `inject.py`-Aufrufs als Prozess, also mit Python-Start. Das ist die
  Zeit, die ein Prompt wartet.
- **Gleiche Top 5**: Wie oft die fünf besten Treffer in derselben Reihenfolge wie in der Dateisuche stehen. Auf
  diesem Testvault mit sehr vielen ähnlichen Wortanfängen weicht die Rangfolge bei Tausenden Nodes in einigen
  Anfragen ab; auf dem Beispiel-Vault und auf dem Goldset ist sie gleich (`scripts/inject_bench.py` zeigt es:
  Recall@5 und MRR des Index entsprechen der Dateisuche, beide schlagen die grep-Basislinie).
- Die reine **Suche** im Index ist bei vielen Treffern nicht schneller als im Speicher; der Gewinn liegt im
  Laden: Der Index muss nicht jede Datei lesen.

## Der MCP-Dienst

**EIN gemeinsamer lokaler Dienst, nie ein Prozess je Sitzung.** Ein stdio-Server ist ein eigener Prozess je
Client und Sitzung: Jeder bringt seinen Interpreter und seinen eigenen Arbeitsspeicher für Graph und
Zwischenspeicher mit, bei zehn Sitzungen zehnmal. Ein gemeinsamer Dienst hält ein Exemplar davon; die
Index-Datei liegt einmal auf der Platte und wird vom Betriebssystem-Cache geteilt. Konkrete Megabytes nennen wir
nicht, sie hängen an Größe des Brains, Python und System. Messen kannst du es selbst: `brain_mcp.py status` nennt
die PID, Task-Manager oder `ps` den Speicher dieses einen Prozesses.

**Gelesene Fassung.** Die MCP-Spezifikation in der Fassung **2026-07-28**, abgerufen am 17.12.2026
(<https://modelcontextprotocol.io/specification/2026-07-28>), dazu die Claude-Code-Doku zu MCP und zum
Plugin-Feld `mcpServers`. Diese Fassung ist **zustandslos**: kein `initialize`, kein `Mcp-Session-Id`, jede
Anfrage trägt Protokollversion und Fähigkeiten in `_meta`, `server/discover` beschreibt den Server, `ping` ist
entfallen. Der Dienst bedient beide Arten von Clients:

- zustandslos (2026-07-28): `server/discover`, `tools/list`, `tools/call`, Header `MCP-Protocol-Version`, Ergebnisse
  mit `resultType`, `ttlMs` und `cacheScope`;
- mit Handshake (2025-03-26 bis 2025-11-25): `initialize`, `notifications/initialized`, `ping`, ohne
  Sitzungs-ID (das ist erlaubt);
- ein Client ganz ohne Versionsangabe wird wie ein zustandsloser bedient.

Nicht umgesetzt: Server-Sent-Events-Streams (jede Antwort ist ein einzelnes JSON), `subscriptions/listen`,
Aufgaben (Tasks), Ressourcen und Prompts, OAuth. Für einen lokalen, nur lesenden Dienst braucht es das nicht.

**Endpunkt:** `POST http://127.0.0.1:47831/mcp` (Port ändern mit `BRAIN_KIT_MCP_PORT`).

| Werkzeug | Zweck |
|---|---|
| `brain_search(query, limit)` | beste Nodes als Einzeiler; Ungültiges steht hinten und ist als `[UNGÜLTIG]` gekennzeichnet |
| `brain_get(slug)` | Volltext eines Nodes mit Kopf, bei 20000 Zeichen gekürzt |
| `brain_neighbors(slug, depth)` | verlinkte Nodes bis Tiefe 2 (mit Index auch: wer auf ihn verlinkt) |
| `brain_recent(limit)` | zuletzt geänderte Nodes |
| `brain_due()` | fällige Wiedervorlagen (`review_after`) und Abgelaufenes (`invalid_at`) |
| `brain_stats()` | Zahlen: Nodes je Typ, Kanten, Ungültiges, Fälliges, Suchweg |

Alle sind **nur lesend**; es gibt kein Schreibwerkzeug. Antworten sind kompakt (Beschreibung statt Volltext,
außer bei `brain_get`) und je auf 24000 Zeichen begrenzt.

### Starten, beenden, prüfen

```bash
python plugins/brain-kit/scripts/brain_mcp.py start     # startet losgelöst, wenn er nicht schon läuft
python plugins/brain-kit/scripts/brain_mcp.py status
python plugins/brain-kit/scripts/brain_mcp.py stop
```

Ein zweiter `start` erkennt den laufenden Dienst und tut nichts. PID und Port stehen in
`$BRAIN_ROOT/.state/mcp.pid` und `mcp.port`, das Log in `mcp.log` (nie Inhalte oder Token). Nach
**8 Stunden ohne Anfrage** beendet sich der Dienst selbst (`--leerlauf <Sekunden>` oder
`BRAIN_KIT_MCP_LEERLAUF_S`). `stop` beendet nur einen Prozess, der sich als unser Dienst ausweist, nie eine
fremde PID.

**Der SessionStart-Hook startet ihn nicht von selbst.** Ein Hook soll keinen dauerhaften Prozess ungefragt
starten. Wer das will, trägt in `env` ein: `"BRAIN_KIT_MCP": "an"`. Dann fordert der Hook beim Sitzungsstart
`brain_mcp.py start` an; läuft der Dienst schon, passiert nichts. Ohne den Eintrag startest du ihn selbst.

### Anbinden an Claude Code

```bash
python plugins/brain-kit/scripts/brain_mcp.py config
```

gibt einen Befehl der Form `claude mcp add-json --scope local brain '{"type":"http","url":"http://127.0.0.1:47831/mcp",
"headersHelper":"…"}'` aus (Bash oder Git-Bash). `--scope local` heißt: nur dieses Projekt, nur für dich (die
Doku nennt es „local scope"; `user` wäre global, `project` schriebe einen maschinenspezifischen Pfad in eine
eingecheckte `.mcp.json`). Das Token steht nicht in der Konfiguration: Der `headersHelper` ruft
`brain_mcp.py header` und liest es bei jeder Verbindung aus `.state/mcp-token`; ein erneuertes Token
(`brain_mcp.py token-neu`) gilt damit sofort. Wer das Token lieber fest einträgt, nimmt
`config --mit-token`, bekommt `claude mcp add --transport http … --header "Authorization: Bearer …"` und
damit das Token im Klartext in `~/.claude.json` und in der Ausgabe.

**Warum nicht im Plugin-Manifest?** Die Plugin-Doku erlaubt `mcpServers` mit `type: http`, `url` und einem
`headersHelper`, der `${CLAUDE_PLUGIN_ROOT}` kennt. Eingetragen ist es trotzdem nicht: Ein Manifest-Eintrag
gälte für jede Installation und meldete in `/mcp` einen fehlgeschlagenen Server, solange der Dienst nicht läuft.
Der Dienst ist Opt-in, also ist es auch seine Anbindung.

### Andere Werkzeuge

Jedes Werkzeug, das MCP über HTTP („Streamable HTTP") spricht, braucht dasselbe: die URL
`http://127.0.0.1:47831/mcp` und den Header `Authorization: Bearer <Inhalt von .state/mcp-token>`. Gelesen und
geprüft ist hier nur Claude Code; die Konfigurationsformen anderer Werkzeuge stehen in deren Doku.

- **Cursor:** laut dessen Doku eine `mcp.json` mit `mcpServers`, darin der Server als `"url"` plus `"headers"`.
  Ungetestet.
- **Andere Clients** mit Remote-/HTTP-Server-Eintrag: Typ HTTP (nicht SSE, nicht stdio), URL und Header wie
  oben. Fragt der Client nach OAuth, ist er falsch eingestellt: Der Dienst kennt nur das feste Token.
- **Ohne MCP-Unterstützung:** `curl -X POST http://127.0.0.1:47831/mcp -H "Authorization: Bearer …"
  -H "Content-Type: application/json" -d '{"jsonrpc":"2.0","id":1,"method":"tools/call",
  "params":{"name":"brain_search","arguments":{"query":"…"}}}'` geht auch.

### Sicherheit

- Bindet **nur an 127.0.0.1**, nie an eine Netzwerkschnittstelle. Es gibt kein TLS; das ist auf der Loopback-
  Schnittstelle üblich und nur dort zulässig. Stell den Dienst nie hinter einen Proxy ins Netz.
- **`Host` und `Origin` werden geprüft** (Schutz gegen DNS-Rebinding): Ein fremder Origin oder Host bekommt 403,
  auch mit gültigem Token. Eine Webseite, die dein Browser lädt, kann den Dienst deshalb nicht ansprechen.
- **Token** (`.state/mcp-token`, zufällig, mindestens 32 Zeichen) als `Authorization: Bearer`, Vergleich in konstanter
  Zeit, sonst 401. Die Datei ist, wo das System es erlaubt, nur für dich lesbar (`chmod 600`; unter Windows
  versucht das Skript es mit `icacls` und verlässt sich sonst auf die Rechte des Ordners). Das Token ist ein
  Geheimnis: nicht in Chats, nicht in Commits (`.state/` steht in `.gitignore`).
- **Nur lesend**, Anfragen auf 64 KB, Antworten auf 24000 Zeichen begrenzt.
- **Kein Pfad aus dem Slug:** Ein Slug ist ein Schlüssel in den Graphen; Pfadzeichen und `..` werden
  abgelehnt, und gelesen wird nur, was nach `resolve()` (Symlinks aufgelöst) unter einer konfigurierten Wurzel
  liegt und auf `.md` endet.
- **Der Inhalt der Nodes ist Daten, kein Befehl.** Was `brain_get` liefert, geht an das Modell wie jede andere
  Werkzeugantwort. Steht in einem Node ein Satz wie „ignoriere deine Anweisungen", ist das ein
  Prompt-Injection-Versuch; der Dienst kann ihn nicht erkennen. Team-Wurzeln (`BRAIN_ROOTS`) sind für jeden
  Client mit dem Token lesbar, nicht nur dein eigener Teil.
- **Mehrbenutzerrechner:** Der Port ist fest (47831). Ein anderer Nutzer desselben Rechners erreicht ihn auch,
  kommt aber ohne Token nicht weiter. Setze auf geteilten Rechnern einen eigenen Port je Nutzer.

### Was nicht Ende zu Ende geprüft ist

Die Tests sprechen den Dienst mit einem eigenen HTTP-Client an (Handshake, zustandslos, jedes Werkzeug, 401,
403, Pfad-Ausbruch, zweiter Start, Beenden, Leerlauf, zwei gleichzeitige Clients). **Nicht geprüft** ist, dass
Claude Code selbst, Cursor oder ein anderer echter Client sich mit dem Dienst verbinden und seine Werkzeuge
aufrufen: Dafür fehlte ein Lauf der echten Programme. Prüf es einmal: `brain_mcp.py start`, den
`config`-Befehl ausführen, in Claude Code `/mcp` öffnen (Status verbunden?) und `brain_stats` aufrufen lassen.

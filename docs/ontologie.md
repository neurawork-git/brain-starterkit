# Die Ontologie des Brains: sieben Knotentypen, sechs Kantenarten

> **Ausführbar hier:** [`vault/check.py`](../vault/check.py) kennt die sieben Typen (Konstante
> `TYPEN`) und weist auf einen unbekannten `type` hin; jeder Typ hat eine Beispiel-Datei im
> [`vault/`](../vault/). Die Kurzfassung steht in [Stufe 1](stufe-1-konvention.md), die
> Schreibregeln für den Compiler in
> [`plugins/brain-kit/engine/AGENTS.md`](../plugins/brain-kit/engine/AGENTS.md).

## Was „Ontologie“ hier heißt

Gemeint ist die verabredete Liste, welche Arten von Dingen im Bestand vorkommen dürfen und wie
sie zusammenhängen: sieben Typen von Nodes und die Verbindungen dazwischen. Das ist keine
Datenbank und keine Software, sondern eine Absprache, die ein Mensch, ein Modell und das
Prüfskript gleichermaßen lesen können. Die klassische Definition stammt von Tom Gruber (1993):
eine Ontologie ist „an explicit specification of a conceptualization“, also die ausdrückliche
Festlegung, welche Begriffe gelten. Genau das leistet diese Seite für das Brain: Wer weiß, dass
es nur diese sieben Arten gibt, schreibt und sucht sicherer, und ein Modell, das den Bestand
pflegt, hat eine klare Liste, in die es einsortieren muss.

## Die sieben Knotentypen

Jeder Node ist eine Datei mit genau einer Aussage; der Typ steht im Feld `type` im Kopf.

| Typ | Deutscher Name | Definition in einem Satz | Woran du ihn erkennst | Pflichtfelder bzw. Besonderheit im Kit | Beispiel-Datei |
|---|---|---|---|---|---|
| `claim` | Aussage | Eine belegte Einzelaussage über die Welt. | „X verhält sich so, Beleg ist Y.“ | Die fünf Pflichtfelder; mit `confidence: high` oder `medium` verweist sie per `**Beleg:**` auf einen `source`-Node, ohne zitierbare Quelle gilt `confidence: low`. Im Zweifel ist ein Node ein `claim`. | [postgres-diskvoll-nur-ueber-dateisystem-diagnostizierbar](../vault/claims/postgres-diskvoll-nur-ueber-dateisystem-diagnostizierbar.md) |
| `feedback` | Arbeitsregel | Eine Regel für die künftige Arbeit, entstanden aus einer Korrektur. | „Mach künftig X statt Y, weil Z.“ | Die fünf Pflichtfelder; die **Konsequenz** ist hier Pflicht, nicht optional. | [jeder-node-braucht-eine-kante](../vault/feedback/jeder-node-braucht-eine-kante.md) |
| `reference` | Nachschlagewerk | Ein Ort oder Zahlenwerk zum Nachschlagen: wo etwas liegt, nicht was es ist. | „Wo steht was, welche Adresse, welche ID?“ | Die fünf Pflichtfelder; nennt den Ort eines Zugangs, nie den Wert. Gern mit `review_after`. | [sicherung-ablageort-datenbank](../vault/references/sicherung-ablageort-datenbank.md) |
| `entity` | Ding, Nabe | Ein Gegenstand, an dem anderes Wissen hängt: Werkzeug, Anbieter, Person, Projektgegenstand. | „Alles, was wir über dieses Ding wissen.“ | Die fünf Pflichtfelder; verweist weiter, statt Inhalte zu wiederholen. In der Suche leicht gedämpft, weil eine Nabe der Orientierung dient, nicht der konkreten Antwort. | [postgres](../vault/entities/postgres.md), [brain-starterkit](../vault/entities/brain-starterkit.md) |
| `project` | Arbeitsstand | Der laufende Stand einer Arbeit: was erledigt ist, was offen bleibt. | „Wo stehen wir, was ist offen?“ | Die fünf Pflichtfelder; wird überschrieben, nicht fortgeschrieben, und verlinkt auf die Nodes, die daraus entstanden. | [beispiel-datenbank-umzug](../vault/projects/beispiel-datenbank-umzug.md) |
| `source` | Quelle | Rohmaterial, aus dem destilliert wurde: Tageslog, Transkript, Dokument, Vorfallbericht. | „Hieraus wurde der Rest abgeleitet.“ | Die fünf Pflichtfelder; `resource:` muss auflösbar sein (Pfad, Sitzungs-ID oder URL mit `retrieved:`). In der Suche gedämpft, weil Rohmaterial selten die Antwort ist. | [vorfall-diskvoll-2026-09-07](../vault/sources/vorfall-diskvoll-2026-09-07.md) |
| `decision` | Entscheidung | Ein Beschluss samt Begründung und verworfener Alternative. | „Wir haben X statt Y beschlossen, weil Z.“ | `status` ist Pflicht (`proposed` oder `accepted`; `check.py` meldet sein Fehlen). Ein Agent schreibt nur `proposed` und reiht den Vorschlag in `decisions/_queue.md` ein; annehmen darf nur ein Mensch. | [wartungsfenster-fuer-datenbank-umzug](../vault/decisions/wartungsfenster-fuer-datenbank-umzug.md) |

Die fünf Pflichtfelder sind `name`, `description`, `type`, `tags` (vier bis acht) und `date`.
Die Beispiele erzählen eine kleine, erfundene Betriebsgeschichte (ein Datenbank-Umzug) und das
Kit selbst; es sind keine echten Vorfälle.

## Woher die Typen kommen

**Aus dem Auto-Memory von Claude Code.** `feedback`, `project` und `reference` stammen von dort:
Laut Dokumentation (<https://code.claude.com/docs/en/memory>) kennt das Auto-Memory die vier
Typen `user`, `feedback`, `project` und `reference`. Das Kit übernimmt drei davon mit
derselben Bedeutung. `user` führt es **nicht** als eigenen Typ. Wie es solche Inhalte heute
handhabt: Vorlieben und Korrekturen des Nutzers, die künftiges Verhalten ändern, gehören als
Arbeitsregel in einen `feedback`-Node (der Compiler liest sie ausdrücklich als wertvollstes
Material); Wissen über eine Person als Gegenstand gehört in einen `entity`-Node. Ein Node mit
`type: user` ist im Kit nicht verboten, aber `check.py` weist darauf hin (siehe unten).

**Eigene Ergänzung für belegte Aussagen.** `claim`, `source`, `entity` und `decision` sind
eine Erweiterung des Kits. Der Gedanke dahinter: Jede Aussage (`claim`) nennt ihre Quelle
(`source`), hängt an einem Ding (`entity`), und Entscheidungen (`decision`) nimmt nur ein
Mensch an. Ein Assistent, der seine eigenen Entscheidungen als Wissen festschreibt, würde sich
seine Bestätigung selbst ausstellen.

**Format.** Das Feld `type` im Kopf und die Beziehungen als Links im Text orientieren sich am
Open Knowledge Format (<https://github.com/open-knowledge-format/open-knowledge-format>), das
eigene Typwerte erlaubt. „Orientiert sich an“ heißt hier ausdrücklich nicht, dass das Kit die
Spezifikation vollständig einhält oder gegen sie geprüft ist.

## Die Kantenarten

Wichtig vorab, damit nichts versprochen wird, was der Code nicht tut: Das Kit führt **keine
benannten Kantentypen** wie `supported_by` oder `contradicts`. Eine Kante ist ein
`[[wikilink]]` im Fließtext; `brain_graph.py` liest alle Links eines Nodes gleich und geht beim
Einspielen eine Kante weit (`neighbors`). Zwei Beziehungen stehen zusätzlich als Kopffeld
(`superseded_by`, `sources`). Die Unterschiede zwischen den Arten sind Konvention aus der
Schreibanweisung, nicht Schema; das Skript prüft nur, ob ein Linkziel existiert und ob ein
Node irgendeine Kante hat.

| Kantenart | Von → nach | Bedeutung | Beispielsatz in der Schreibweise des Kits |
|---|---|---|---|
| Verwandt | beliebig → beliebig | Zwei Nodes gehören thematisch zusammen. Die Zeile `Verwandt:` am Ende. | `Verwandt: [[postgres]] · [[wartungsfenster-fuer-datenbank-umzug]]` |
| Beleg | `claim` → `source` | Die Aussage stützt sich auf dieses Rohmaterial. Pflicht bei `confidence: high` oder `medium`. | `**Beleg:** [[vorfall-diskvoll-2026-09-07]]` |
| Nabe | beliebig → `entity` | Der Node handelt von diesem Ding; die Nabe sammelt alles dazu. | `Verwandt: [[postgres]]` in einem Claim über die Datenbank |
| Ablösung | alt → neu | Der alte Node gilt nicht mehr, der neue tritt an seine Stelle. Kopffeld `superseded_by`; `check.py` meldet ein Ziel, das nicht existiert, und `--faellig` listet es. | `superseded_by: nachfolger-slug` im Kopf des alten Nodes |
| Quellenliste | beliebig → Beleg | Belege im Kopf: Slugs von `source`-Nodes, Dateipfade ohne Benutzerpfad oder URLs. Geprüft wird nur, dass die Liste nicht leer ist, nicht, dass jeder Eintrag auflöst. | `sources: [vorfall-diskvoll-2026-09-07]` |
| Gegenbeleg | alt → neu | Eine Aussage wurde widerlegt: Der alte Node bleibt durchgestrichen stehen, mit datiertem Marker und Link auf die Widerlegung. | `⛔ WIDERLEGT 09.09.2026 — siehe [[neuer-node]]. Nicht umsetzen.` |

Ein Link auf etwas noch Ungeschriebenes ist erlaubt (er markiert die nächste Lücke), ein toter
Link wird von `check.py` trotzdem gemeldet. Ein Link auf sich selbst und ein Link aus der
Indexdatei `MEMORY.md` binden einen Node nicht an.

## Eigene Typen ergänzen

**Wann ja:** wenn ein wiederkehrendes Ding keinem der sieben Typen passt und du es gezielt
suchen oder auflisten willst, etwa „Vorfallbericht“ mit eigener Pflichtstruktur, die sich bei
jedem Fall wiederholt.

**Wann nein:** im Zweifel `claim`. Ein neuer Typ kostet Pflege (Vorlage, Prüfung, Schreibregeln),
und die meisten Wünsche lassen sich mit Tags und einem Link auf eine `entity`-Nabe erfüllen.
Ein Typ, der nur ein Thema meint, ist ein Tag.

**Was zu ändern ist:**

1. [`vault/templates/node.md`](../vault/templates/node.md): den Typ in die Auswahlzeile
   eintragen.
2. [`vault/check.py`](../vault/check.py): den Typ in der Konstante `TYPEN` ergänzen.
   Ohne das meldet das Skript einen Hinweis (nie einen Fehler, der Bestand bleibt gültig).
3. [`plugins/brain-kit/engine/AGENTS.md`](../plugins/brain-kit/engine/AGENTS.md): Tabelle
   „Typen und Ordner“ um Typ, Ordner und Schreibrecht erweitern, sonst legt der Compiler ihn nie an.
4. Diese Seite und die Tabelle in [Stufe 1](stufe-1-konvention.md) anpassen, ein Beispiel-Node
   im `vault/` ergänzen. Der Test der Doku verlangt beides.

**Für Teams:** Eine gemeinsame Ontologie ist die Voraussetzung dafür, dass Aussagen aus mehreren
privaten Beständen in einen gemeinsamen passen. Wer `claim` anders versteht als die Kollegin,
bekommt beim Übernehmen per Pull Request Aussagen, die zwar formal passen, aber nicht
dasselbe meinen. Einigt euch deshalb vor dem ersten Übernehmen auf diese Liste; der Weg vom
privaten in den gemeinsamen Bestand steht in [Stufe 6](stufe-6-team.md).

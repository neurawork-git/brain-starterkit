# Goldset-Vorlage: Prompt, erwarteter Node

Ein **Goldset** ist eine eingefrorene Liste von Prompts, zu denen du vorher festlegst,
welcher Node die Antwort tragen soll. `scripts/inject_bench.py` lässt jeden Prompt durch
dieselbe Suche laufen, die der Einspiel-Hook benutzt, und misst, wo der erwartete Node
landet. Kein Modellaufruf, keine Kosten, ein Lauf dauert Sekundenbruchteile.

```bash
python scripts/inject_bench.py                       # Beispiel-Vault + diese Datei
python scripts/inject_bench.py --root "$BRAIN_ROOT" --goldset mein-goldset.md
```

**Diese 20 Zeilen sind Muster, keine echten Prompts.** Sie sind im Stil echter Prompts
geschrieben (kurz, unvollständig, mit Tippfehlern, zwei Sprachen in einem Satz) und zielen
auf die Beispiel-Nodes in [`vault/`](../vault/), damit der Bench ohne Vorarbeit läuft.
Für deinen eigenen Vault ersetzt du sie durch **echte** Prompts aus deinen Sitzungen:
Nimm die, bei denen du dir gewünscht hättest, dass Claude etwas Bestimmtes schon wüsste.

## Format

Eine Markdown-Tabelle mit zwei Spalten. Die zweite Spalte nennt den erwarteten Slug,
in Backticks; mehrere gleichwertige Slugs je in eigenen Backticks (der beste Rang zählt). Alles andere
in der Datei liest der Bench nicht.

| Prompt | Erwarteter Node |
|---|---|
| Wieso findet die suche meinen node nicht, der hat doch keine links | `jeder-node-braucht-eine-kante` |
| wir haben jede menge orphans im obsidian graph, was ist da los | `jeder-node-braucht-eine-kante` |
| Zählt ein Verweis aus MEMORY.md eigentlich als Kante? | `jeder-node-braucht-eine-kante` |
| Soll ich den alten Node einfach löschen, wenn er falsch war? | `widerlegtes-markieren-statt-loeschen` |
| die aussage stimmt nicht mehr, wie markieren wir das als widerlegt | `widerlegtes-markieren-statt-loeschen` |
| Wie war das mit dem WIDERLEGT-Marker und durchstreichen? | `widerlegtes-markieren-statt-loeschen` |
| Postgres meldet 40% frei aber schreiben geht nicht mehr | `postgres-diskvoll-nur-ueber-dateisystem-diagnostizierbar` |
| platte voll im container, welcher befehl zeigt die wahrheit | `postgres-diskvoll-nur-ueber-dateisystem-diagnostizierbar` |
| disk full auf dem db server, wo schau ich zuerst | `postgres-diskvoll-nur-ueber-dateisystem-diagnostizierbar` |
| Gibt es eine Übersicht zu allem rund um den Betrieb von Postgres | `postgres` |
| Wo liegt das Backup der Datenbank und wer darf restoren? | `sicherung-ablageort-datenbank` |
| backup bucket db, wann läuft die sicherung | `sicherung-ablageort-datenbank` |
| Wie komme ich an die Wiederherstellung der Sicherung | `sicherung-ablageort-datenbank` |
| Wie weit ist der Umzug der Datenbank auf den neuen Server? | `beispiel-datenbank-umzug` |
| migration status postgres neuer server, was ist noch offen | `beispiel-datenbank-umzug` |
| Machen wir den Umzug am Wochenende oder im laufenden Betrieb? | `wartungsfenster-fuer-datenbank-umzug` |
| wartungsfenster vorschlag, wurde das angenommen | `wartungsfenster-fuer-datenbank-umzug` |
| Was ist das Brain Starterkit und wie baue ich es nach | `brain-starterkit` |
| Starterkit für das Gedächtnis, wie fange ich an | `brain-starterkit` |
| Wer entscheidet eigentlich, ob eine Entscheidung angenommen wird? | `wartungsfenster-fuer-datenbank-umzug` |
| ja mach das bitte genau so weiter | nichts |
| Warum eigentlich nicht, was meinst du dazu | nichts |

## Was die Zahlen heißen

Auf den neun Beispiel-Nodes ist die Messung fast trivial, weil es wenig zu verwechseln
gibt. Aussagekräftig wird sie ab ein paar hundert Nodes und eigenen Prompts.

- **Recall@5:** Anteil der Prompts, bei denen der erwartete Node unter den besten fünf
  Treffern steht. Das ist die Zahl, die zählt: Der Hook spielt genau fünf ein.
- **MRR:** Mittel von 1/Rang des erwarteten Nodes (Rang 1 gibt 1, Rang 2 gibt 0,5; nicht
  unter den besten zehn gibt 0). Sie zeigt, ob der Treffer vorn oder gerade noch so
  drin ist.

Die Suche ist lexikalisch. Ein Prompt, dessen Wörter weder in `tags`, Titel, Slug noch
`description` des erwarteten Nodes vorkommen, wird verfehlt, und das ist ein Befund über
den Node, nicht über die Suche: Schreib die Wörter in die Tags, die jemand tippt.

## Die Regel, ohne die die Messung wertlos ist

**Das Goldset wird nie an ein Messergebnis angepasst.** Wer eine Zeile ändert, weil die
Suche sie nicht trifft, misst ab dann die eigene Erwartung. Änderungen nur mit Datum und
Begründung, am besten als eigener Commit.

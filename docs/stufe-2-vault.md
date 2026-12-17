# Stufe 2 — Der Vault

> **Ausführbar hier:** [`vault/`](../vault/) — Skelett, Vorlage, drei
> Beispiel-Nodes und [`vault/check.py`](../vault/check.py).

Ein Ordner, sonst nichts. Kein Server, keine Datenbank, kein Vektorindex — Markdown
in Git. Das ist keine Sparversion, sondern die Bedingung dafür, dass jedes Werkzeug
darauf zugreifen kann: Obsidian, `grep`, ein Agent, ein hochgeladener ZIP-Ordner in
einem ChatGPT-Projekt.

## Ordnerstruktur

```
vault/
  MEMORY.md          ← der Index. Nur Zeiger, nie Inhalt.
  claims/            ← belegte Einzelaussagen (der Großteil)
  feedback/          ← Arbeitsregeln aus Korrekturen
  references/        ← Zugänge, Instanzen, Zahlenwerke (der Ort, nie der Wert)
  entities/          ← Kunden, Anbieter, Werkzeuge — die Naben
  projects/          ← laufende Arbeitsstände
  sources/           ← Rohmaterial, aus dem destilliert wurde
  decisions/         ← Entscheidungen; _queue.md listet die offenen Vorschläge
  templates/node.md  ← Vorlage
  check.py           ← Prüfskript
  .gitignore         ← hält Rohmaterial und Laufzeitzustand aus dem Repo
```

Dazu legt das Plugin bei Bedarf Punktordner an: `.daily/` (Tageslogs), `.dream/`
(Vorschläge aus `/dream`), `.inject-log/` (Protokoll des Einspiel-Hooks), `.promote/` und
`.state/`. Sie sind Rohmaterial und Laufzeitzustand, keine Nodes; `check.py` und die Suche
überspringen sie, und die mitgelieferte `.gitignore` hält sie aus Git heraus. Dasselbe gilt für
`_vorschlaege/` (Vorschläge des Prüftors, siehe [Stufe 4](stufe-4-plugin.md#prüftor-für-die-verdichtung)).

**Ist dein Brain schon ein Git-Repo, in dem `.daily/` (oder `.state/`, `.inject-log/`) versioniert
wurde?** Die `.gitignore` wirkt nur auf Dateien, die git noch nicht kennt. Nimm die Rohdaten
aus dem Index, ohne sie von der Platte zu löschen:

```bash
cp vault/.gitignore <dein-brain>/.gitignore    # oder die Zeilen von Hand ergänzen
git -C <dein-brain> rm --cached -r .daily .state .inject-log
git -C <dein-brain> commit -m "Rohdaten aus dem Index nehmen"
```

Die Historie behält die alten Stände; steckten darin Zugangsdaten, gehört das in eine eigene
Aufräumaktion, nicht in diesen Befehl.

Ordner sind Bequemlichkeit, nicht Semantik: der Typ steht im Frontmatter. Verschiebe
eine Datei, und nichts bricht — die `[[wikilinks]]` sind namensbasiert, nicht
pfadbasiert.

## Loslegen

1. `vault/` an den Ort kopieren, wo du ihn versionierst.
2. Die neun Beispiel-Nodes lesen, dann löschen oder überschreiben.
3. Zwei Wochen lang nach jeder nennenswerten Arbeitseinheit einen Node schreiben.
4. `python vault/check.py <dein-vault>` laufen lassen, bevor du committest.

## Das Prüfskript

```
python check.py <dein-vault>             # prüft Kopf, Pflichtfelder, Links, Waisen
python check.py <dein-vault> --faellig   # listet Fälliges: review_after, invalid_at, superseded_by
python check.py --selftest               # prüft das Skript selbst
```

Es versteht beide Kopfformen, die flache dieser Konvention und das native Format von
Claude Code (Felder eingerückt unter `metadata:`, `timestamp` statt `date`). Punktordner
wie `.daily` und `.dream`, Dateien mit führendem `_` und `templates/` überspringt es.

Es meldet diese Klassen von Fehlern:

| Meldung | Bedeutung | Warum das teuer ist |
|---|---|---|
| `kein Frontmatter` | Datei hat gar keinen YAML-Kopf | Die Datei ist für jede Suche und jede Injektion **unsichtbar**. Sie sieht im Ordner gesund aus. |
| `Feld fehlt` | Pflichtfeld nicht gesetzt | Ohne `tags` und `description` fehlt die Suchfläche; der Node wird nur über Titel und Fließtext gefunden. |
| `toter Link` | `[[ziel]]` zeigt auf nichts | Entweder Tippfehler oder eine Lücke. Beides willst du sehen. |
| `Waise` | Node ohne ein- und ausgehende Kante zu einem anderen Node | Wird nie als Nachbar eines Treffers eingespielt und taucht nur auf, wenn der Prompt seine Wörter trifft. Der häufigste stille Ausfall. Links auf `MEMORY.md`, `_`-Dateien, Vorlagen oder sich selbst zählen nicht als Anbindung. |
| `Dateiname kommt mehrfach vor` | zwei Nodes heißen gleich (`claims/x.md`, `projects/x.md`) | Ein Link `[[x]]` und `superseded_by` treffen nur einen von beiden. Umbenennen. |
| `MEMORY.md: … Zeilen` / `… KB` | die Indexdatei ist länger, als Claude Code lädt | Claude Code lädt nur die ersten 200 Zeilen oder 25 KB ([Doku](https://code.claude.com/docs/en/memory)); der Rest fehlt still. Sektionen nach `topics/<thema>/INDEX.md` auslagern. |
| `Prüfung gilt nicht` | `reviewed_by`/`reviewed_at` unvollständig oder älter als die letzte Änderung | Eine veraltete Prüfung ist keine Prüfung. Erneut prüfen. |
| `N Tags` | weniger als vier oder mehr als acht Tags | Tags sind die Suchfläche; ohne sie ist ein Node nur durch Zufall auffindbar. |

Tote Links sind nicht immer Fehler: ein Link auf einen noch ungeschriebenen Node ist
eine gültige Notiz an dich selbst. Waisen sind fast immer welche.

**Ein Verweis aus `MEMORY.md` zählt nicht als Anbindung.** Der Index verlinkt fast alles
und würde jede Waise übertünchen. Eine Kante muss aus einem anderen Node kommen oder in
einen führen.

**Was das Skript nicht findet:** Widersprüche zwischen Nodes und Dubletten. Beides braucht
ein Urteil, keine Regel — dafür gibt es [`/dream`](stufe-5-dreaming.md) oder den
Kalendertermin, den Stufe 5 beschreibt.

## Lebensdauer (optional)

Manches Wissen hat ein Verfallsdatum. Vier optionale Felder im Kopf halten das fest:

| Feld | Bedeutung |
|---|---|
| `valid_from` | gilt erst ab diesem Tag |
| `review_after` | spätestens dann erneut prüfen |
| `invalid_at` | ab diesem Tag nicht mehr gültig (älterer Name `sunset` wird weiter gelesen) |
| `superseded_by` | Slug des Nodes, der diesen ablöst |

Daten als `JJJJ-MM-TT`. `python check.py <vault> --faellig` listet, was fällig oder
abgelaufen ist; es endet mit Exit 1, wenn eine Prüfung fällig oder ein Node abgelaufen
ist. `check.py` meldet außerdem ein `superseded_by`, das auf keinen Node zeigt, und ein
`invalid_at`, das nicht nach `valid_from` liegt.

**Was nicht mehr gilt, wird nicht eingespielt.** Der Einspiel-Hook ([Stufe 4](stufe-4-plugin.md))
lässt Abgelaufenes, Abgelöstes und noch nicht Gültiges aus dem Kontext heraus; bei einem
abgelösten Node steht sein gültiger Nachfolger an der Stelle („löst … ab"). Die Suche selbst
(`BrainGraph.search`) findet solche Nodes weiter und ordnet sie hinter jeden gültigen Treffer.
Nichts davon löscht etwas: Die Datei bleibt, mit ihrer Geschichte.

## Herkunft und Prüfstand (optional)

| Feld | Bedeutung |
|---|---|
| `sources` | Liste der Belege: Slugs von `source`-Nodes, Dateipfade ohne Benutzerpfad, URLs |
| `asserted_by` | wer für die Aussage einsteht |
| `reviewed_by` | der **Mensch**, der sie geprüft hat |
| `reviewed_at` | Datum dieser Prüfung |

Eine Prüfung zählt nur, wenn `reviewed_at` nicht **vor** der letzten inhaltlichen Änderung
liegt (`modified`, sonst `date`). Wer einen geprüften Node inhaltlich ändert und `date` neu
setzt, hat damit wieder eine ungeprüfte Aussage: `check.py` meldet „Prüfung gilt nicht", und
`/promote` lässt den Node nicht durch. Die Einspielung kennzeichnet Team-Nodes als „geprüft"
oder „ungeprüft". Das Schema lehnt sich an das Open Knowledge Format an
([markt-und-alternativen.md](markt-und-alternativen.md)), ohne es zu übernehmen.

## Obsidian (optional)

Den Ordner als Vault öffnen. Die Graphenansicht zeigt sofort, was Stufe 1 abstrakt
behauptet: Nodes ohne Kanten liegen als isolierte Punkte am Rand. Das ist die
billigste Qualitätskontrolle, die es für diesen Ansatz gibt.

Obsidian gleicht `-` und `_` in Linkzielen **nicht** an. `[[mein-node]]` findet
`mein_node.md` nicht. Bleib bei Bindestrichen, überall.

## Verwendung ohne Agent

Ein ChatGPT-Projekt nimmt hochgeladene Dateien. Lade `MEMORY.md` plus die Nodes des
laufenden Themas hoch, nicht den ganzen Ordner — sonst gewinnt Menge über Relevanz.
Der Systemprompt aus Stufe 1 gilt unverändert.

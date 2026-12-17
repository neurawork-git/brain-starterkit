---
description: Context Priming — Index, offene Entscheidungen, Projekt-Kontext, jüngste Arbeit laden
---

# Context Priming

Lade den vollständigen Arbeitskontext für diese Sitzung.

---

## Voraussetzung

`$BRAIN_ROOT` muss gesetzt sein. Ist es das nicht, melde es und brich ab — rate keinen
Pfad.

## STEP 1: Index laden

`$BRAIN_ROOT/MEMORY.md` ist der schlanke Index in den Graphen. Orientiere dich über
Identität, Präferenzen, laufende Systeme und die immer geltenden Regeln.

Für gezielten Recall nicht blind Dateien lesen, sondern: Index → Suche über die
`description`-Zeilen (`grep -ril "<begriff>" "$BRAIN_ROOT" --include=*.md`) → den
`[[wikilinks]]` des Treffers folgen. Ein bis zwei Schritte reichen fast immer.

Ist `BRAIN_ROOTS` gesetzt, liegen dort zusätzliche Bestände (Team), nur zum Lesen. Such
dort mit, schreib aber nie hinein.

## STEP 2: Offene Entscheidungen prüfen (Freigabe durch den Menschen)

Lies `$BRAIN_ROOT/decisions/_queue.md` (falls vorhanden). Entscheidungen werden nur als
`proposed` geschrieben und eingereiht — **nur du nimmst sie an.** Liste offene
Vorschläge kurz auf, damit sie nicht liegen bleiben.

## STEP 3: Projekt-Kontext laden

Lies die `CLAUDE.md` des aktuellen Repos (und ggf. `docs/`) für projektspezifischen
Kontext.

## STEP 4: Letzte Arbeit prüfen

Lies das jüngste Tageslog unter `$BRAIN_ROOT/.daily/` (die letzten ein bis zwei
Sitzungsblöcke). Fehlt der Ordner, überspring den Schritt und sag das.

## STEP 5: Zusammenfassung

```
KONTEXT GELADEN

AKTUELLES PROJEKT:
- Repo: [Name]  ·  Zweck: [aus CLAUDE.md]

LETZTE ARBEIT:
- [Datum]: [aus dem jüngsten Tageslog]

OFFENE ENTSCHEIDUNGEN: [N aus decisions/_queue.md, oder „keine"]

BRAIN: Index geladen ([N] Nodes)
```

---

## Regeln

- Daten aus angebundenen Systemen immer live abfragen — nie aus dem Gedächtnis.
- Kompakt halten: Übersicht, nicht Details.
- Graph zuerst: Prüf den Graphen, bevor du eine Rückfrage stellst.
- Ist eine Quelle oder der Graph nicht erreichbar: melden und mit dem Verfügbaren
  weitermachen.

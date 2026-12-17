---
name: <kebab-case, identisch zum Dateinamen ohne .md>
description: "<ein Satz. Danach wird gesucht — schreib ihn wie eine Suchanfrage, nicht wie eine Überschrift. In Anführungszeichen, weil ein Doppelpunkt im Satz sonst das YAML bricht.>"
type: <claim | feedback | reference | entity | project | source | decision>
tags: [<vier bis acht Schlagworte>]
date: <YYYY-MM-DD>
# Optional, nur setzen wenn es wirklich gilt (alle als YYYY-MM-DD, außer superseded_by):
# valid_from: <gilt erst ab diesem Tag>
# review_after: <spätestens dann erneut prüfen>
# invalid_at: <ab diesem Tag nicht mehr gültig; älterer Name: sunset>
# superseded_by: <slug des Nodes, der diesen ablöst>
# sources: [<belege>]  (Slugs von source-Nodes, Dateipfade ohne Benutzerpfad, URLs)
# asserted_by: <wer für die Aussage einsteht — im Team-Bestand>
# reviewed_by: <der Mensch, der geprüft hat — nie ein Agent>
# reviewed_at: <Datum der Prüfung; gilt nur, wenn nicht vor `date`>
# status: proposed   (Pflicht bei type: decision; nur ein Mensch setzt accepted)
---

<Die Aussage in zwei bis fünf Sätzen. Ohne Bezug auf das Gespräch, aus dem sie stammt.>

**Beleg:** <Vorfall, Ticket, Datei, Messung, Zitat — irgendetwas Nachprüfbares.>
**Konsequenz:** <Was man künftig anders macht. Bei type: claim optional, bei feedback Pflicht.>

Offen: <Was ungeklärt blieb. Weglassen, wenn nichts offen ist — kein Platzhalter.>

Verwandt: [[<node>]] · [[<node>]]

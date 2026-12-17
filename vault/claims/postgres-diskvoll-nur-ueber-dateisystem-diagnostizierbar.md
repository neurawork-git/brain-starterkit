---
name: postgres-diskvoll-nur-ueber-dateisystem-diagnostizierbar
description: "Freier Platz laut Datenbank-Statistik weicht vom echten Dateisystem ab; nur df im Container zeigt die Wahrheit."
type: claim
tags: [postgres, betrieb, diagnose, platte-voll, disk-full, df]
date: 2026-09-09
confidence: high
---

Die Statistiksicht der Datenbank meldete 40 % frei, während Schreibvorgänge
scheiterten. `df -h` im Container zeigte 100 % belegt — die Statistik zählt gelöschte,
aber noch nicht freigegebene Seiten mit.

**Beleg:** [[vorfall-diskvoll-2026-09-07]]
**Konsequenz:** Bei „Platte voll" zuerst `df` im Container, nie die DB-Statistik.

Verwandt: [[postgres]] · [[wartungsfenster-fuer-datenbank-umzug]]

---
name: wartungsfenster-fuer-datenbank-umzug
description: "Vorschlag: den Datenbank-Umzug im Wochenendfenster statt im laufenden Betrieb durchführen."
type: decision
status: proposed
tags: [umzug, wartungsfenster, entscheidung, postgres, migration]
date: 2026-09-09
---

Beispiel für einen `decision`-Node. Der Compiler schreibt ihn nur mit
`status: proposed` und reiht ihn in `decisions/_queue.md` ein. Annehmen darf nur ein Mensch.

**Vorschlag:** Umzug im Wochenendfenster. **Alternative:** laufender Betrieb mit
Replikation, verworfen wegen des höheren Aufwands. Hintergrund:
[[beispiel-datenbank-umzug]] und [[postgres-diskvoll-nur-ueber-dateisystem-diagnostizierbar]].

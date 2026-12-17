---
name: vorfall-diskvoll-2026-09-07
description: "Vorfallprotokoll vom 07.09.2026: Schreibfehler bei angeblich 40 % freiem Platz."
type: source
tags: [vorfall, postgres, platte-voll, protokoll, disk-full]
date: 2026-09-09
resource: ".daily/2026-09-07.md"
retrieved: 2026-09-09
---

Rohmaterial zum Vorfall: Schreibvorgänge scheiterten, die Statistik meldete 40 % frei,
`df` im Container zeigte 100 %. Daraus destilliert: [[postgres-diskvoll-nur-ueber-dateisystem-diagnostizierbar]].

Verwandt: [[postgres]]

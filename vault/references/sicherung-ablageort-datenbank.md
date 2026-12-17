---
name: sicherung-ablageort-datenbank
description: "Wo die nächtliche Datenbanksicherung liegt und wer sie zurückspielen darf — nur der Ort, nie ein Zugangswert."
type: reference
tags: [backup, sicherung, postgres, restore, wiederherstellung]
date: 2026-09-09
review_after: 2027-03-31
---

Die Sicherung liegt im Objektspeicher des Betriebsteams, Bucket `db-sicherung`, einmal
täglich um 02:00. Zurückspielen darf, wer im Betriebsteam ist. Die Zugangsdaten stehen
im Passwortspeicher unter „Datenbank Sicherung", **nie in diesem Node**.

`review_after` ist gesetzt, weil Ablageorte sich ändern: `python check.py --faellig`
meldet den Node, sobald das Datum erreicht ist.

Verwandt: [[postgres]]

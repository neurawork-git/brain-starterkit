---
description: Vorschläge der Verdichtung (Prüftor) einzeln annehmen oder verwerfen
---

# Review — Vorschläge prüfen

Gilt nur, wenn die Verdichtung im Prüfmodus läuft (`BRAIN_KIT_VERDICHTEN=pruefen` in der
`env` von `settings.json`). Dann schreibt sie neue und geänderte Nodes nicht in den
Graphen, sondern als Vorschlag nach `$BRAIN_ROOT/_vorschlaege/<slug>/`. Dieser Befehl
nimmt sie **einzeln** an oder verwirft sie. Ohne den Schalter (Standard `direkt`) gibt es
nichts zu prüfen.

Nichts hier ist automatisch: Du nimmst nichts an, was der Mensch nicht gesehen und
bestätigt hat. Das gilt für jeden Vorschlag, auch für scheinbar offensichtliche.

Das Werkzeug ist `engine/vorschlag.py` im Plugin; den Pfad des Plugins zeigt `/plugin`
unter den Details von `brain-kit`.

---

## Voraussetzung

`$BRAIN_ROOT` muss gesetzt sein. Ist es das nicht, melde es und brich ab.

## STEP 1: Liste

`${CLAUDE_PLUGIN_ROOT}` setzt Claude Code beim Laden dieses Befehls auf den Pfad des Plugins ein ([Doku](https://code.claude.com/docs/en/plugins-reference#environment-variables)). Steht im Aufruf noch der Platzhalter selbst, wurde der Befehl ohne das Plugin kopiert; dann gilt statt seiner der Ordner `plugins/brain-kit/` des geklonten Repos.

```bash
python "${CLAUDE_PLUGIN_ROOT}/engine/vorschlag.py" liste
```

Keine Vorschläge: „Nichts zu prüfen." → STOPP.

## STEP 2: Je Vorschlag zeigen und fragen

Für jeden Vorschlag, nacheinander:

```bash
python "${CLAUDE_PLUGIN_ROOT}/engine/vorschlag.py" zeige <slug>
```

Zeig dem Menschen die Prüfdatei (Quelle, Art, Begründung, Konfidenz) und den Node. Bei
einer Änderung zeig, was sich gegenüber dem bestehenden Node ändert (lies ihn und nenne die
Unterschiede in zwei, drei Sätzen). Prüf mit ihm, ob die Aussage

1. aus der Quelle belegt ist (nichts erfunden),
2. dauerhaft und handlungsleitend ist,
3. nicht schon im Graphen steht (Dublette) und
4. weder Zugang noch Personenbezug noch einen Begriff aus `.scrub-terms` trägt.

Frag dann: **annehmen**, **verwerfen** (mit Grund) oder **liegen lassen**.

## STEP 3: Ausführen

```bash
python "${CLAUDE_PLUGIN_ROOT}/engine/vorschlag.py" annehmen <slug>      # legt den Node im Typ-Ordner ab
python "${CLAUDE_PLUGIN_ROOT}/engine/vorschlag.py" verwerfen <slug> <Grund>
```

`annehmen` hebt bei einer Änderung die alte Fassung unter
`_vorschlaege/_angenommen/<slug>-<Zeit>/vorher.md` auf, verschiebt den Vorschlag dorthin
und gibt die **Indexzeile** aus. Trag diese eine Zeile in `$BRAIN_ROOT/MEMORY.md` unter die
passende Sektion ein (unter ~160 Zeichen; die Datei darf 200 Zeilen und 25 KB nicht
überschreiten, sonst fehlt der Rest beim Laden). Verwerfen verschiebt nach
`_vorschlaege/_verworfen/`. Gelöscht wird nichts.

Lehnt das Skript ab („sieht nach einem Zugang aus"), nimm nicht selbst Hand an den Inhalt:
zeig die Meldung und lass den Menschen den Vorschlag bereinigen.

Ein `decision`-Node bleibt auch nach dem Annehmen `status: proposed`; ihn nimmt nur der
Mensch in `decisions/_queue.md` an.

## STEP 4: Berichten

```
REVIEW ABGESCHLOSSEN

Angenommen:   [N]  [slug, …]
Verworfen:    [N]  [slug — Grund, …]
Liegen lassen:[N]
Index:        [N] Zeilen in MEMORY.md ergänzt
```

---

## Regeln

- **Einzeln, nie in Serie bestätigen** — ein „ja" gilt für genau einen Vorschlag.
- **Nichts löschen**: Verwerfen und Annehmen verschieben nur.
- Vorschläge enthalten Rohmaterial aus Sitzungen: Sie gehören nie in einen gemeinsamen
  Bestand, nur geprüfte Nodes (`/promote`).

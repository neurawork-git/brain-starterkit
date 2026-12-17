---
description: Einen Node für den gemeinsamen Team-Bestand vorbereiten — Prüfung, Herkunft, Branch- und PR-Vorschlag; pusht nie selbst
---

# Promote — einen Node ins Team geben

Das persönliche Brain bleibt privat. Eine geprüfte Aussage kann in den gemeinsamen
Bestand wandern, ein Git-Repo, das das Team per Pull Request pflegt. Dieser Befehl
bereitet **einen** Node dafür vor. Er veröffentlicht nichts.

Aufruf: `/promote <slug>` (Dateiname ohne `.md`).

---

## Die eiserne Regel

**Du schreibst nur in `$BRAIN_ROOT`, und du pushst nie.** Der gemeinsame Bestand liegt
in `BRAIN_ROOTS` und ist für dich schreibgeschützt. Alles, was dieser Befehl erzeugt,
landet in `$BRAIN_ROOT/.promote/<slug>/` (ein Punktordner, nicht im Graphen). Kopieren,
committen und pushen macht der Mensch mit den Befehlen, die du vorschlägst.

Ist `BRAIN_ROOT` nicht gesetzt, melde das und brich ab.

## STEP 1: Node finden

Such `<slug>.md` unter `$BRAIN_ROOT`. Fehlt er oder gibt es mehrere, sag das und frag.
Nimm nur Nodes aus der eigenen Wurzel, nie aus `BRAIN_ROOTS`.

Ein `decision`-Node mit `status: proposed` ist nicht reif: Er wartet auf einen Menschen.
Sag das und brich ab.

## STEP 2: Prüfen

```bash
python "${CLAUDE_PLUGIN_ROOT}/scripts/promote_check.py" "$BRAIN_ROOT/<ordner>/<slug>.md"
```

Das Skript prüft fünf Dinge und gibt nur Zeilennummern aus, nie den gefundenen Wert:

1. **Sperrliste:** Kommt ein Begriff aus `$BRAIN_ROOT/.scrub-terms` im Node vor?
2. **Schlüsselmuster:** Sieht etwas aus wie ein Zugang (Schlüssel, Token, Passwort)?
3. **Kopf:** Fehlen Pflichtfelder (`name`, `description`, `type`, `tags`, `date`)?
4. **Prüfung:** Trägt der Node eine gültige **menschliche** Prüfung (`reviewed_by`,
   `reviewed_at`, nicht vor der letzten Änderung)? Ohne sie ist der Node nicht reif.
5. **Sperrliste geladen?** Fehlt `$BRAIN_ROOT/.scrub-terms` oder ist sie leer, meldet das
   Skript einen Befund: ohne Liste ist „sauber" nicht belegt. Dazu absolute Benutzerpfade,
   Mailadressen und Hostnamen mit interner Endung.

`${CLAUDE_PLUGIN_ROOT}` setzt Claude Code beim Laden dieses Befehls auf den Pfad des Plugins ein ([Doku](https://code.claude.com/docs/en/plugins-reference#environment-variables)). Steht im Aufruf noch der Platzhalter selbst, wurde der Befehl ohne das Plugin kopiert; dann gilt statt seiner der Ordner `plugins/brain-kit/` des geklonten Repos. Bei jedem
Befund: stopp, zeig die Zeilennummern, lass den Menschen entscheiden. Entferne nichts
selbst und lass dir keinen Befund „wegerklären".

Prüf außerdem von Hand, was ein Skript nicht erkennt: Personen- und Kundenbezug, interne
Hostnamen, Aussagen, die nur für dich gelten. Der gemeinsame Bestand ist ein Ort, den
andere lesen.

## STEP 3: Herkunft setzen

Leg eine Kopie unter `$BRAIN_ROOT/.promote/<slug>/<slug>.md` an (das Original bleibt
unverändert) und setz im Kopf `asserted_by: <Name oder Kürzel>`. Frag den Menschen, wie er
im Team heißen will. Rate nicht und nimm keinen Namen aus Git, ohne zu fragen.

`asserted_by` sagt, **wer für die Aussage einsteht**, nicht wer sie getippt hat.

**Prüfung:** `reviewed_by` und `reviewed_at` trägt **der Mensch** ein, der den Node gelesen
und gegen den Beleg gehalten hat — nie du. Frag, ob er das getan hat, und lass ihn die zwei
Felder in der Kopie selbst setzen (oder sag ihm die Zeilen). Ein Agent als Prüfer, oder ein
`reviewed_at` vor der letzten Änderung (`date`/`modified`), lässt `promote_check.py` scheitern.
Danach STEP 2 erneut.

## STEP 4: Branch und PR vorschlagen

Schreib `$BRAIN_ROOT/.promote/<slug>/PR.md` mit:

- Titel: `Node: <slug>` und ein Satz, was die Aussage ist,
- Beleg und Konsequenz aus dem Node, in zwei Sätzen,
- welche Nodes im Bestand sie berührt (Wikilinks, die im Team-Bestand existieren),
- Ergebnis der Prüfung aus STEP 2.

Zeig dann die Befehle, die **der Mensch** im Klon des gemeinsamen Repos ausführt, mit dem
Pfad, den du aus `BRAIN_ROOTS` kennst:

```bash
git -C <team-repo> switch -c node/<slug>
cp "$BRAIN_ROOT/.promote/<slug>/<slug>.md" "<team-repo>/<ordner>/"
git -C <team-repo> add <ordner>/<slug>.md
git -C <team-repo> commit -m "Node: <slug>"
# prüfen, dann: git push -u origin node/<slug>  und den PR mit PR.md eröffnen
```

Führ keinen dieser Befehle aus.

## STEP 5: Berichten

```
PROMOTE VORBEREITET — <slug>

Prüfung:   [sauber | N Befunde in Zeilen …]
Herkunft:  asserted_by: <wert>
Ablage:    $BRAIN_ROOT/.promote/<slug>/
Nächster Schritt (du): die Befehle oben im Team-Repo ausführen, PR eröffnen.
```

---

## Regeln

- **Nur lesen im Team-Bestand, nur schreiben in `.promote/`.**
- **Nie pushen, nie `gh pr create`, nie mergen.** Auch nicht „zur Vorbereitung".
- Rohlogs (`.daily/`) gehen nie in den gemeinsamen Bestand, nur geprüfte Nodes.
- Findet die Prüfung etwas, ist das Ergebnis „nicht reif", nicht „fast fertig".

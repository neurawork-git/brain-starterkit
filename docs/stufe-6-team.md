# Stufe 6 — Vom Ich zum Team

> **Ausführbar hier:** der Befehl `/promote` und die Umgebungsvariable `BRAIN_ROOTS` aus
> [`plugins/brain-kit/`](../plugins/brain-kit/). Wer allein arbeitet, braucht diese Stufe
> nicht.

Bis hier gehört der Graph einer Person. Das ist Absicht: Ein persönliches Brain enthält
Halbfertiges, Meinungen, Zugangsorte und Gesprächsmaterial, und genau darum funktioniert es
so gut, dass niemand es lesen muss. Sobald ein Team dasselbe Wissen braucht, stehen zwei
einfache Lösungen im Raum, und beide sind falsch:

- **Ein gemeinsames Brain für alle.** Jeder schreibt hinein, die automatische Verdichtung
  schreibt hinein, und nach einem Monat weiß niemand mehr, wer für eine Aussage einsteht.
  Ein Ort, in den Rohlogs fließen, ist nie sauber.
- **Das persönliche Brain teilen.** Es ist nicht dafür gebaut. Darin steht, was du
  gerade denkst, nicht, was gilt.

## Die Mischform

**Das persönliche Brain bleibt privat. Geprüfte Aussagen wandern einzeln, per Pull Request,
in einen gemeinsamen Bestand.**

Zwei Ebenen, persönlich und gemeinsam, sind bei den Anbietern üblich, nicht unsere Erfindung:
GitHub Copilot teilt geprüfte Repository-Fakten mit Mitarbeitenden und lässt sie nach 90
Tagen ablaufen, Claude Tag in Slack führt Gedächtnis je Kanal, Claude Code selbst teilt im
Team über eingecheckte Dateien (Stand 17.12.2026, laut deren Dokumentation; Quellen in
[markt-und-alternativen.md](markt-und-alternativen.md)). Was dort fehlt, ist ein Freigabeweg
vom persönlichen in den gemeinsamen Bestand mit Prüfung und Herkunft. Den bildet die
Mischform ab: Der Pull Request ist die Freigabe, `reviewed_by` und `asserted_by` sind die
Herkunft.

```
mein-brain/                    firmen-brain/  (Git-Repo, Pull Requests)
  .daily/      Rohlogs  ✗         claims/
  .dream/      Vorschläge ✗       feedback/
  claims/      ──┐                entities/
  feedback/      │ /promote       ...
  ...            └──────────────▶ Pull Request, Review, Merge
```

| | Persönliches Brain | Gemeinsamer Bestand |
|---|---|---|
| Wer schreibt | du und deine Hooks | Menschen, per Pull Request |
| Was liegt dort | Nodes, Rohlogs, Vorschläge | nur geprüfte Nodes, **nie** Rohlogs |
| Wer haftet | niemand, es ist deins | `asserted_by` nennt, wer einsteht; `reviewed_by` wer geprüft hat |
| Wo | `BRAIN_ROOT` | in `BRAIN_ROOTS`, nur lesend |

**Rohlogs bleiben lokal.** `.daily/`, `.dream/`, `.inject-log/` und `.promote/` stehen in
der mitgelieferten `vault/.gitignore` und gehören in keinen gemeinsamen Bestand.

## Herkunft und Prüfung: `asserted_by`, `reviewed_by`

Ein Node im gemeinsamen Bestand trägt im Kopf, **wer für die Aussage einsteht** und **wer sie
geprüft hat**:

```yaml
sources: [vorfall-diskvoll-2026-09-07]
asserted_by: Maria
reviewed_by: Jonas
reviewed_at: 2026-12-17
```

`asserted_by` ist nicht der, der den Text getippt hat, sondern der, den man fragt, wenn die
Aussage nicht mehr stimmt. `reviewed_by` ist ein **Mensch**, der den Node gegen den Beleg
gehalten hat; ein Agent trägt sich dort nie ein. Die Prüfung gilt nur, solange der Node sich
seither inhaltlich nicht geändert hat: Liegt `reviewed_at` vor `date` (der letzten Änderung),
zählt sie nicht. `/promote` setzt `asserted_by` beim Vorbereiten; `promote_check.py` verlangt
eine gültige menschliche Prüfung, bevor ein Node als reif gilt. Die Einspielung zeigt hinter
Treffern aus dem Team-Bestand Herkunft und Prüfstand (`[Team: ordner/firmen-brain · Maria · geprüft]`,
sonst `ungeprüft`).

## Lesen aus mehreren Wurzeln: `BRAIN_ROOTS`

```json
{
  "env": {
    "BRAIN_ROOT": "C:/Users/ich/mein-brain",
    "BRAIN_ROOTS": "C:/Users/ich/firmen-brain"
  }
}
```

- `BRAIN_ROOT` bleibt Pflicht und ist die **einzige Wurzel, in die geschrieben wird**:
  Tageslogs, Verdichtung, `.inject-log`, alles.
- `BRAIN_ROOTS` nennt **zusätzliche Wurzeln, nur zum Lesen**, getrennt mit `;` (unter macOS
  und Linux geht auch `:`). Fehlende Ordner entfallen still.
- Der Einspiel-Hook ([Stufe 4](stufe-4-plugin.md)) durchsucht alle Wurzeln und markiert
  Treffer aus fremden mit `[Team: <eltern>/<ordner>]` (zwei Team-Wurzeln heißen oft beide
  `brain`; der Elternordner trennt sie). Auch Links werden über alle Wurzeln
  aufgelöst: Ein eigener Node darf auf einen Team-Node zeigen.
- Tragen zwei Wurzeln denselben Slug, **gewinnt die frühere**, also deine eigene vor dem
  Team. Dein Node überlagert den gemeinsamen, nicht umgekehrt. Bei gleich starken Treffern
  steht außerdem dein eigener vor dem aus dem Team.
- `BRAIN_ROOTS` allein genügt nicht: Ohne `BRAIN_ROOT` tun die Hooks nichts.

Den gemeinsamen Bestand hältst du als gewöhnlichen Git-Klon aktuell (`git pull`). Das
Plugin schreibt dort nie, und `check.py firmen-brain` prüft ihn wie jeden Vault.

## Nach oben geben: `/promote`

```
/promote postgres-diskvoll-nur-ueber-dateisystem-diagnostizierbar
```

Der Befehl bereitet **einen** Node für den gemeinsamen Bestand vor:

1. **Prüfen** mit [`scripts/promote_check.py`](../plugins/brain-kit/scripts/promote_check.py):
   Kommt ein Begriff deiner Sperrliste `$BRAIN_ROOT/.scrub-terms` im Node vor (fehlt die Liste,
   ist das selbst ein Befund)? Sieht etwas nach einem Zugang aus, nach einem absoluten
   Benutzerpfad, einer Mailadresse oder einem internen Hostnamen? Fehlen Pflichtfelder?
   Fehlt die gültige menschliche Prüfung? Die Ausgabe nennt nur Zeilennummern, nie den Fund.
2. **Herkunft setzen:** eine Kopie unter `$BRAIN_ROOT/.promote/<slug>/` bekommt
   `asserted_by`. Das Original bleibt unverändert.
3. **Branch und PR vorschlagen:** ein PR-Text und die Git-Befehle, die **du** im Klon des
   gemeinsamen Repos ausführst.

**Der Befehl pusht nie, öffnet nie einen PR und schreibt nie in den gemeinsamen Bestand.**
Er schreibt nur in `.promote/` im eigenen Brain. Den Rest macht der Mensch, und das ist der
Punkt: Wer einsteht, schaut vorher selbst hin.

Findet die Prüfung etwas, ist das Ergebnis „nicht reif". Ein Befund wird nicht
weggeredet; er wird behoben, und dann läuft die Prüfung erneut.

## Datenschutz und Mitbestimmung (Hinweis, keine Rechtsberatung)

Mitschriften aus Arbeitssitzungen können **personenbezogene Daten** enthalten: Namen von
Kolleginnen, Kunden, Gesprächsinhalte, Hinweise auf Leistung oder Verhalten. Wer im Team ein
Gedächtnis aufbaut, das solche Mitschriften verdichtet, sollte **den Datenschutz und, wo es
einen gibt, den Betriebsrat früh einbinden**, bevor der Bestand wächst, nicht danach. Das
Kit hilft dabei in kleinem Rahmen: Rohlogs bleiben persönlich und lokal, in den gemeinsamen
Bestand geht nur, was ein Mensch geprüft hat, und die Sperrliste hält Namen heraus. Ob das
für euren Einsatz genügt, ist eine Frage für eure Datenschutz- und Rechtsberatung, nicht für
dieses Repo.

## Was ins Team gehört und was nicht

| Gehört in den gemeinsamen Bestand | Bleibt im persönlichen Brain |
|---|---|
| belegte Einzelaussagen (`claim`) mit Quelle | Vermutungen, Halbfertiges |
| Arbeitsregeln, auf die sich das Team geeinigt hat (`feedback`) | persönliche Vorlieben |
| Naben (`entity`) für gemeinsame Werkzeuge und Kunden | Notizen zu einzelnen Personen |
| angenommene Entscheidungen (`decision`, `status: accepted`) | Vorschläge (`proposed`) |
| Orte von Zugängen (`reference`) | Zugangswerte, immer und überall |

Ein `decision`-Node mit `status: proposed` ist nicht reif für die Weitergabe: Er wartet auf
einen Menschen, und im Team ist das ein anderer Mensch als du.

## Pflege im Team

- **Lebensdauer:** `review_after`, `invalid_at` und `superseded_by` ([Stufe 2](stufe-2-vault.md#lebensdauer-optional))
  gehören im gemeinsamen Bestand mehr noch als im eigenen gesetzt: Niemand erinnert sich an
  die Aussage eines anderen. `check.py firmen-brain --faellig` lässt sich als regelmäßiger
  Job (etwa als geplanter CI-Lauf) betreiben.
- **Widerlegtes** bekommt auch hier einen datierten Marker mit Gegenbeleg, kein `git rm`.
- **Qualität messen:** Das [Goldset](../beispiele/goldset-vorlage.md) lässt sich gegen den
  gemeinsamen Bestand fahren (`inject_bench.py --root firmen-brain --goldset …`). Ob das Team
  den Bestand findet, ist eine andere Frage als, ob du deinen findest.

## Grenzen

- **Kein Berechtigungsmodell.** Wer den Klon lesen darf, liest alles darin. Was nicht jeder
  sehen soll, gehört in einen anderen Bestand.
- **Keine automatische Übernahme.** Wissen wandert nur durch einen Pull Request. Das ist
  langsamer als ein geteilter Ordner und der Grund, warum man dem Ergebnis trauen kann.
- **Keine Synchronisation.** `git pull` und `git push` sind deine Sache.
- Automatisch destillierte Nodes sind Vorschläge ([Stufe 4](stufe-4-plugin.md)); sie
  wandern nicht ungeprüft ins Team.

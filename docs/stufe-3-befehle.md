# Stufe 3 — Die Befehle

Ab hier arbeitet der Assistent am Gedächtnis mit, statt dass du es von Hand pflegst.
Befehle, die bei uns im Betrieb laufen — keine Nachbauten für dieses Repo.

## Ausführbar hier

[`plugins/brain-kit/`](../plugins/brain-kit/)

```
/plugin marketplace add https://github.com/neurawork-git/brain-starterkit
/plugin install brain-kit@brain-starterkit
```

Sitzung neu starten, sonst tauchen die Befehle nicht auf. Die Befehlsliste wird beim
Start eingelesen. Die Einträge in `~/.claude/settings.json` (`autoMemoryDirectory` und
`BRAIN_ROOT`) und den Prüfschritt nach der Installation erklärt das
[README](../README.md#von-hand-loslegen-claude-code-mit-plugin).

Ohne Plugin geht es nur für vier der acht Befehle: `/primer`, `/diary`, `/daily-summary`
und `/dream` sind reine Anweisungen. Die Dateien aus `plugins/brain-kit/commands/` nach
`~/.claude/commands/` kopieren, Sitzung neu starten, fertig. `/consolidate`, `/promote`, `/review` und `/index` rufen dagegen Skripte des Plugins auf
(`engine/markiere.py`, `scripts/promote_check.py`, `engine/vorschlag.py`, `scripts/brain_index.py`); kopierst du nur die Befehlsdatei, läuft der erste Schritt ins Leere.
In diesen vier Dateien steht `${CLAUDE_PLUGIN_ROOT}`: Claude Code ersetzt es beim Laden des
Befehls durch den Pfad des installierten Plugins, aber nur, wenn der Befehl aus einem Plugin
kommt ([Doku](https://code.claude.com/docs/en/plugins-reference#environment-variables)). Wer sie
ohne Plugin nutzen will, ersetzt den Platzhalter in der kopierten Datei durch den Ordner
`plugins/brain-kit/` seines Klons. Die Hooks aus [Stufe 4](stufe-4-plugin.md) kommen ohne das
Plugin nie mit.

Alle Befehle brauchen `BRAIN_ROOT` als absoluten Pfad. Fehlt die Variable, brechen sie
mit einer Meldung ab, statt einen Pfad zu raten. Einzige Ausnahme: `/daily-summary` meldet
das Fehlen und schreibt den Bericht dann aus den übrigen Quellen (Commits).

> **Achtung, Kosten:** Das Plugin installiert in einem Zug auch die Hooks aus
> [Stufe 4](stufe-4-plugin.md). Sobald `BRAIN_ROOT` gesetzt ist, läuft damit ein
> `claude -p` je Sitzungsende und je Kompaktierung und eines je Tageslog am Folgetag, auf
> deinem Konto. Wer nur die Befehle will, setzt in `env` `BRAIN_SKIP_CAPTURE=1` und
> `BRAIN_SKIP_COMPILE=1` (das Einspielen vor jedem Prompt ist lokal und kostet nichts) oder
> kopiert die vier Befehlsdateien ohne Skript-Aufruf wie oben beschrieben.

## Was jeder erledigt

Das Plugin bringt **acht** Befehle. Vier gehören zu dieser Stufe:

| Befehl | Aufgabe | Wann |
|---|---|---|
| `/primer` | Lädt Index, offene Entscheidungen, Projekt-Kontext und die jüngste Arbeit | Beginn einer Sitzung, in die du Kontext brauchst |
| `/diary` | Sichert den Ertrag der laufenden Sitzung ins Tageslog | Mitten in einer langen Sitzung, oder wenn das automatische Sichern nicht lief |
| `/consolidate` | Destilliert unverarbeitete Tageslogs zu typisierten Nodes und zieht den Index nach; `/consolidate heute` nimmt das heutige Log mit | Wenn Rohmaterial liegen geblieben ist oder du nicht bis morgen warten willst |
| `/daily-summary` | Tagesbericht aus Tageslog, Commits, Compile-Stand und offenen Entscheidungen | Feierabend |

Die anderen vier stehen bei ihren Stufen: `/dream` in [Stufe 5](stufe-5-dreaming.md),
`/promote` in [Stufe 6](stufe-6-team.md), `/index` in [Stufe 7](stufe-7-mcp-und-index.md); `/review` gehört
zum Prüftor der Verdichtung ([Stufe 4](stufe-4-plugin.md#prüftor-für-die-verdichtung)).

## Die Arbeitsteilung dahinter

`/diary` schreibt Rohmaterial in ein Tageslog. `/consolidate` macht daraus typisierte
Nodes. Der Refinement-Lauf aus Stufe 5 arbeitet auf den fertigen Nodes.

Wer die drei vermischt, bekommt eines von beidem: Dubletten, weil dasselbe zweimal
destilliert wird, oder einen Lauf, der sein eigenes Ergebnis beim nächsten Mal als
Beleg liest.

Deshalb schreibt `/diary` **keine** Nodes, auch wenn es naheliegt. Rohmaterial und
destilliertes Wissen bleiben getrennt, weil nur so nachvollziehbar bleibt, woher eine
Aussage kommt.

## Zwei Dinge, die sie bewusst nicht tun

**Keine Entscheidung annehmen.** Ein `decision`-Node wird als Vorschlag geschrieben
und in `decisions/_queue.md` gehängt. Annehmen darf nur ein Mensch. Ein Assistent, der
seine eigenen Entscheidungen als Wissen festschreibt, baut sich seine Bestätigung
selbst.

**Nichts löschen.** Widerlegtes bekommt einen datierten Marker mit Gegenbeleg, der
alte Absatz bleibt durchgestrichen stehen. Sonst findet die nächste Sitzung dieselbe
Quelle und läuft denselben Irrweg noch einmal.

## Grenze dieser Stufe

Ein Befehl läuft, wenn du ihn tippst. `/diary` am Ende einer Sitzung vergisst man
genau dann, wenn die Sitzung lang und ertragreich war.

Das ist der Grund für Stufe 4, und der einzige: Dort erledigen Hooks das Einspielen,
Sichern und Destillieren von selbst, und die Befehle bleiben als Handgriff für den Fall,
dass ein Lauf ausfällt.

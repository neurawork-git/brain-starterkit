# Der Compiler-Prompt

Die Verdichtung aus [Stufe 4](../docs/stufe-4-plugin.md) ruft `claude -p` mit einem Prompt
auf, der aus vier Teilen besteht. Die Spezifikation, der größte davon, liegt als Datei im
Plugin und ist **dieselbe**, die der Lauf dem Modell übergibt:

**[`plugins/brain-kit/engine/AGENTS.md`](../plugins/brain-kit/engine/AGENTS.md)**

Sie steht dort und nicht hier, damit es nur eine Fassung gibt. Eine Kopie in `beispiele/`
würde beim ersten Update veralten, und ein Beispiel, das vom Betrieb abweicht, ist schlimmer
als keins. Die Spezifikation legt fest, was dieses Kit sonst nur verteilt erklärt: Kopfformat
mit `name` als Slug und `date`, vier bis acht Tags, sieben Typen mit ihren Ordnern
(`projects/` für Arbeitsstände, `decisions/` nur als Vorschlag), Dubletten-Sperre und
Vier-Tore-Filter.

Sie ist auf Englisch, weil sie als Prompt an das Modell geht. Das ist keine Empfehlung, nur
eine Tatsache über diese Datei; die Nodes selbst entstehen in der Sprache des Logs.

## Wie sie aufgerufen wird

[`engine/compile.py`](../plugins/brain-kit/engine/compile.py) baut den Prompt aus vier
Teilen. Mehr Rahmen gibt es nicht:

```text
You are the memory compiler for the graph at the ABSOLUTE root: <absoluter Pfad>
Work with absolute paths under <absoluter Pfad>. Make NO git commits.
...

## Compiler spec (AGENTS.md) - follow it EXACTLY
<die gesamte Spezifikation>

## Current index (MEMORY.md)
<Inhalt von MEMORY.md>

## Daily log to compile: <dateiname>
<Inhalt des Rohlogs>

## Task
Distil the daily log into typed nodes per the spec. Grep existing nodes and MEMORY.md
before writing (update in place, never duplicate). Most logs yield few or no nodes - that
is correct. Decisions are PROPOSED only. End with the one-line output the spec requires.
```

Der Aufruf selbst, wie ihn `engine/compile.py` baut: `claude -p --permission-mode acceptEdits
--tools Read,Write,Edit,Glob,Grep --allowedTools Read,Write,Edit,Glob,Grep --strict-mcp-config`,
Arbeitsverzeichnis ist der Brain-Ordner. Der Unterschied zwischen den beiden Listen ist
wichtig: `--tools` bestimmt, welche Werkzeuge es im Lauf überhaupt gibt; `--allowedTools` ist nur
eine Freigabeliste (ohne Rückfrage erlaubt) und sperrt allein nichts. `--strict-mcp-config`
lässt die MCP-Server aus deiner Konfiguration weg. Kein Bash, kein Netz, keine fremden Werkzeuge:
Der Lauf kann lesen, suchen und Dateien schreiben, mehr nicht. Das sichert der Test
`test_compile_werkzeugsatz_ist_begrenzt_und_log_ist_daten`.

Drei Dinge daran sind Absicht und in dieser Reihenfolge gelernt worden:

1. **Der Index geht mit in den Prompt.** Ohne ihn schreibt der Lauf Dubletten,
   weil er nicht weiß, was schon da ist.
2. **„Die meisten Logs ergeben keine Nodes" steht ausdrücklich drin.** Fehlt der Satz,
   liefert das Modell trotzdem etwas — es ist darauf trainiert, nützlich zu wirken. Der
   Satz ist die Erlaubnis, nichts zu tun.
3. **Die Ausgabe ist eine Zeile.** Alles andere macht den Lauf unprüfbar.

## Wo die Messung verankert ist

Die Spezifikation verlangt Tags als Suchfläche, weil der Einspiel-Hook sie dreifach
gewichtet. Ob das trägt, misst
[`scripts/inject_bench.py`](../scripts/inject_bench.py) gegen ein
[Goldset](goldset-vorlage.md), mit derselben Suchfunktion, die der Hook benutzt. Eine
Spezifikation ohne solche Messung behauptet nur, dass ihre Regeln wirken.

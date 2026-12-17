"""SessionStart: Ist ein Tageslog noch unverarbeitet, startet die Verdichtung.

Die Verdichtung läuft beim ersten Sitzungsstart des Folgetags, nicht nachts und nicht
nach einer Uhrzeit: Sie hängt an Aktivität. Das heutige Log bleibt ausgenommen, weil
noch daran angehängt wird; jedes frühere Log, dessen Hash nicht im Stand steht, ist
Rückstand und wird nachgeholt, auch wenn mehrere Tage verpasst wurden.

Eine Uhrzeit als Auslöser wäre falsch gewesen: Wer nie nach 18 Uhr eine Sitzung beendet,
bekäme nie eine Verdichtung, während jeder Hook gesund aussieht.

Der Hook selbst ist ein Dateivergleich plus ein losgelöster Start, in Millisekunden
erledigt. Die Sperre wird atomar angelegt (`compile.lock`), `compile.py` frischt sie je
Log auf; scheitern Logs, pausiert der Auslöser vier Stunden (`compile.backoff`).

Zwei Nebenaufgaben beim Start: Liegengebliebene Auszüge, deren Zusammenfassung scheiterte,
gehen erneut an `flush.py`; und ist `MEMORY.md` länger, als Claude Code lädt (200 Zeilen,
25 KB), steht ein Hinweis im Kontext der Sitzung.
Dazu: Gibt es einen SQLite-Index (`.index/`, siehe `/index`), startet losgelöst
`scripts/brain_index.py aktualisieren`. Das ist lokal und ohne Modell, läuft darum auch mit
`BRAIN_SKIP_COMPILE=1` und ist mit `BRAIN_KIT_INDEX=aus` abschaltbar.
Opt-in: Steht in `env` `BRAIN_KIT_MCP=an`, startet der Hook den gemeinsamen lokalen MCP-Dienst
(`scripts/brain_mcp.py start`, erkennt einen laufenden Dienst und tut dann nichts). Ohne den Eintrag
startet er nie einen dauerhaften Prozess.
Ohne `BRAIN_ROOT`, mit `BRAIN_SKIP_COMPILE=1` (für die Verdichtung) und in Kindprozessen: still Exit 0.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

PLUGIN = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PLUGIN / "lib"))

from kitconfig import offene_logs  # noqa: E402,F401  (auch von den Tests über dieses Modul genutzt)

# Wie lange eine Sperre frisch bleibt, wenn der Lauf sie nicht auffrischt (compile.py tut es
# je Log). Dazu: Pause nach einem Lauf, in dem Logs scheiterten.
SPERRE_FRISCH_S = 25 * 60
BACKOFF_S = 4 * 3600
# Liegengebliebene Auszüge (Modellaufruf des Sicherns gescheitert) erneut versuchen.
AUSZUG_MIN_ALTER_S = 10 * 60
AUSZUG_MAX_ALTER_S = 7 * 24 * 3600
AUSZUG_MAX_JE_START = 3
_AUSZUG = re.compile(r"^flush-(?:end|compact)-(?P<sitzung>.+)-\d{8}-\d{6}\.md$")


def _starte(befehl: list[str], env: dict) -> None:
    kwargs: dict = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = (subprocess.CREATE_NEW_PROCESS_GROUP
                                   | subprocess.CREATE_NO_WINDOW)
    else:
        kwargs["start_new_session"] = True
    subprocess.Popen(befehl, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, env=env, **kwargs)


def starte_liegengebliebene_auszuege(root: Path, zustand: Path) -> int:
    """Auszüge, deren Zusammenfassung scheiterte, noch einmal an `flush.py` geben."""
    import kitconfig
    jetzt = time.time()
    gestartet = 0
    for pfad in sorted(zustand.glob("flush-*.md")):
        m = _AUSZUG.match(pfad.name)
        if not m:
            continue
        try:
            alter = jetzt - pfad.stat().st_mtime
        except OSError:
            continue
        if not AUSZUG_MIN_ALTER_S <= alter <= AUSZUG_MAX_ALTER_S:
            continue
        try:
            os.utime(pfad)  # erst in zehn Minuten wieder, auch wenn dieser Versuch scheitert
            _starte([sys.executable, str(PLUGIN / "engine" / "flush.py"), str(pfad), m.group("sitzung")],
                    {**os.environ})
        except OSError:
            continue
        gestartet += 1
        kitconfig.logge(root, "compile-trigger", f"Auszug erneut gestartet: {pfad.name}")
        if gestartet >= AUSZUG_MAX_JE_START:
            break
    return gestartet


def starte_indexpflege(root: Path) -> bool:
    """Gibt es einen Index (`/index bauen`), zieht ein losgelöster Lauf ihn beim Sitzungsstart nach,
    damit der Hook vor dem ersten Prompt nichts mehr einlesen muss. Kein Modellaufruf, kein Anlegen:
    Ohne vorhandenen Index passiert nichts. `BRAIN_KIT_INDEX=aus` schaltet es ab."""
    import kitconfig
    from index import BrainIndex, index_aus
    if index_aus() or not BrainIndex(kitconfig.alle_wurzeln() or [root]).datei.is_file():
        return False
    _starte([sys.executable, str(PLUGIN / "scripts" / "brain_index.py"), "aktualisieren"],
            {**os.environ, kitconfig.KIND_VARIABLE: "1"})
    kitconfig.logge(root, "compile-trigger", "Indexpflege gestartet")
    return True


def starte_mcp(root: Path) -> bool:
    """Opt-in (`BRAIN_KIT_MCP=an`): startet den gemeinsamen lokalen MCP-Dienst. `brain_mcp.py start`
    erkennt einen laufenden Dienst und tut dann nichts, es entsteht also nie ein zweiter."""
    import kitconfig
    if not kitconfig.mcp_an():
        return False
    _starte([sys.executable, str(PLUGIN / "scripts" / "brain_mcp.py"), "start"],
            {**os.environ, kitconfig.KIND_VARIABLE: "1"})
    kitconfig.logge(root, "compile-trigger", "MCP-Dienst: Start angefordert (BRAIN_KIT_MCP=an)")
    return True


def starte_verdichtung(root: Path, zustand: Path) -> None:
    import kitconfig
    offen = offene_logs(root, zustand / "state.json", kitconfig.heute())
    if not offen:
        return
    sperre = zustand / "compile.lock"
    backoff = zustand / "compile.backoff"
    if kitconfig.frische_sperre(sperre, SPERRE_FRISCH_S) or kitconfig.frische_sperre(backoff, BACKOFF_S):
        return
    # Atomar: zwei gleichzeitige Sitzungsstarts können nicht beide die Sperre bekommen.
    if not kitconfig.nimm_sperre(sperre, SPERRE_FRISCH_S):
        return
    try:
        _starte([sys.executable, str(PLUGIN / "engine" / "compile.py")],
                {**os.environ, kitconfig.KIND_VARIABLE: "1", "BRAIN_KIT_SPERRE_GEHALTEN": "1"})
    except Exception as e:  # keine Sperre bei Fehlstart: der nächste Start darf es erneut versuchen
        kitconfig.gib_sperre_frei(sperre)
        kitconfig.logge(root, "compile-trigger", f"Start gescheitert: {e}")
        return
    kitconfig.logge(root, "compile-trigger",
                    f"gestartet, Rückstand {len(offen)}: " + ", ".join(p.name for p in offen[:5]))


def main() -> None:
    import kitconfig

    if kitconfig.ist_kindprozess():
        return
    root = kitconfig.brain_root()
    if root is None:
        return
    try:
        sys.stdin.buffer.read()
    except Exception:
        pass
    # Der Hinweis auf eine zu lange MEMORY.md kommt unabhängig von der Verdichtung.
    hinweis = kitconfig.memory_befund(root)
    if hinweis:
        print(json.dumps({"hookSpecificOutput": {
            "hookEventName": "SessionStart", "additionalContext": "BRAIN-KIT: " + hinweis}}))
    try:
        starte_indexpflege(root)  # lokal, ohne Modell: darum auch mit BRAIN_SKIP_COMPILE
    except Exception as e:
        kitconfig.logge(root, "compile-trigger", f"Indexpflege nicht gestartet: {e}")
    try:
        starte_mcp(root)
    except Exception as e:
        kitconfig.logge(root, "compile-trigger", f"MCP-Dienst nicht gestartet: {e}")
    if os.environ.get("BRAIN_SKIP_COMPILE"):
        return
    zustand = kitconfig.zustandsordner(root)
    if not os.environ.get("BRAIN_SKIP_CAPTURE"):
        starte_liegengebliebene_auszuege(root, zustand)
    starte_verdichtung(root, zustand)


if __name__ == "__main__":
    try:
        main()
    except BaseException:
        pass
    sys.exit(0)

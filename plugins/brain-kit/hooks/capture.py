"""SessionEnd und PreCompact: den Ertrag der Sitzung für das Tageslog sichern.

    capture.py end        # Sitzungsende
    capture.py compact    # kurz bevor Claude Code den Kontext zusammenfasst

Der Hook selbst ruft kein Modell auf. Beim Sitzungsende reicht er das Transkript nur
losgelöst an `engine/flush.py` weiter (SessionEnd hat ein festes Budget von 1,5 s); bei
PreCompact zieht er selbst die neuen Turns aus dem Transkript, schwärzt Zugangsdaten und
Sperrbegriffe (`lib/transkript.py`, `lib/mask.py`) und legt den Auszug in den
Zustandsordner. Erst der Hintergrundlauf fragt `claude -p` — auf dem eigenen Konto —, was
behaltenswert ist, und hängt die Antwort an `$BRAIN_ROOT/.daily/<datum>.md`.

`PreCompact` ist der wichtigere der beiden: Er feuert, bevor der volle Kontext
verworfen wird, sonst wäre gerade das Detail weg, das den späteren Node trägt.

Ohne `BRAIN_ROOT`, in Kindprozessen und bei jedem Fehler: still Exit 0.
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

PLUGIN = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PLUGIN / "lib"))

from transkript import MAX_TURNS, MAX_ZEICHEN, MIN_TURNS, erzeuge_auszug, ziehe_kontext  # noqa: E402,F401


def starte_losgeloest(befehl: list[str]) -> None:
    kwargs: dict = {}
    if sys.platform == "win32":
        # CREATE_NO_WINDOW statt DETACHED_PROCESS: ein Kind ohne Konsole, das wiederum
        # `claude` startet, öffnete sonst ein sichtbares Konsolenfenster.
        kwargs["creationflags"] = (subprocess.CREATE_NEW_PROCESS_GROUP
                                   | subprocess.CREATE_NO_WINDOW)
    else:
        kwargs["start_new_session"] = True
    subprocess.Popen(befehl, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, env={**os.environ}, **kwargs)


def main() -> None:
    import kitconfig

    if kitconfig.ist_kindprozess() or os.environ.get("BRAIN_SKIP_CAPTURE"):
        return
    root = kitconfig.brain_root()
    if root is None:
        return
    modus = sys.argv[1] if len(sys.argv) > 1 and sys.argv[1] in MIN_TURNS else "end"
    eingabe = kitconfig.lies_hook_eingabe()
    sitzung = str(eingabe.get("session_id") or "unbekannt")
    pfad = eingabe.get("transcript_path")
    if not pfad or not isinstance(pfad, str) or not Path(pfad).exists():
        kitconfig.logge(root, modus, f"übersprungen: kein Transkript (Sitzung {sitzung})")
        return

    flush = str(PLUGIN / "engine" / "flush.py")
    if modus == "end":
        # SessionEnd hat ein festes Budget von 1,5 s, das ein Plugin nicht anheben kann.
        # Deshalb hier nichts lesen, nichts schwärzen: sofort losgelöst weiterreichen.
        starte_losgeloest([sys.executable, flush, "--transkript", pfad, "end", sitzung])
        kitconfig.logge(root, modus, f"flush losgelöst gestartet (Sitzung {sitzung})")
        return

    # PreCompact hat Zeit, und hier kann der Auszug sofort fest stehen, bevor der Kontext fällt.
    datei = erzeuge_auszug(root, modus, sitzung, Path(pfad))
    if datei is None:
        return
    starte_losgeloest([sys.executable, flush, str(datei), sitzung])
    kitconfig.logge(root, modus, f"flush gestartet: {datei.name}")


if __name__ == "__main__":
    try:
        main()
    except BaseException:
        pass
    sys.exit(0)

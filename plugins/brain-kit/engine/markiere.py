"""Der Stand der Verdichtung von Hand: anzeigen und nachtragen.

    python markiere.py --offen                 # Logs, die noch verdichtet werden müssen
    python markiere.py --offen --mit-heute     # auch das heutige Log
    python markiere.py <log> [<log> ...]       # Logs als verdichtet eintragen

Das ist dieselbe Buchführung, die der Auslöser beim Sitzungsstart und `compile.py` benutzen
(`<BRAIN_ROOT>/.state/state.json`, Hash je Log). `/consolidate` ruft dieses Skript, damit ein
von Hand verdichtetes Log am nächsten Morgen nicht noch einmal automatisch verdichtet wird,
und ein Log ohne neue Nodes nicht dauerhaft als Rückstand gilt.
"""
from __future__ import annotations

import sys
from pathlib import Path

PLUGIN = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PLUGIN / "lib"))

import kitconfig  # noqa: E402


def main(argv: list[str]) -> int:
    root = kitconfig.brain_root()
    if root is None:
        print("BRAIN_ROOT ist nicht gesetzt oder kein Ordner.")
        return 1
    stand_datei = kitconfig.zustandsordner(root) / "state.json"
    if "--offen" in argv:
        offen = kitconfig.offene_logs(root, stand_datei, kitconfig.heute(),
                                      mit_heute="--mit-heute" in argv)
        for pfad in offen:
            print(pfad)
        if not offen:
            print("Nichts zu verdichten.")
        return 0
    logs = [a for a in argv if not a.startswith("--")]
    if not logs:
        print(__doc__)
        return 2
    for roh in logs:
        pfad = Path(roh)
        if not pfad.is_absolute():
            pfad = root / ".daily" / pfad.name
        if not pfad.is_file():
            print(f"Nicht gefunden: {roh}")
            return 1
        kitconfig.markiere_verdichtet(stand_datei, pfad)
        print(f"verdichtet eingetragen: {pfad.name}")
    return 0


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    raise SystemExit(main(sys.argv[1:]))

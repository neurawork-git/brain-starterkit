"""Verwaltung des SQLite-Volltextindex (`lib/index.py`): bauen, aktualisieren, Status, löschen.

    python brain_index.py bauen            # löscht den Index und baut ihn aus den Dateien neu
    python brain_index.py aktualisieren    # nur geänderte, neue und entfernte Dateien
    python brain_index.py status           # Größe, Zahl der Nodes, Abweichungen von den Dateien
    python brain_index.py pruefen          # Exit 1, wenn Index und Dateien nicht übereinstimmen
    python brain_index.py loeschen         # entfernt .index/ (die Markdown-Dateien bleiben)

Optionen: `--root <BRAIN_ROOT>` (sonst die Umgebungsvariable), `--ordner <pfad>` (Index
woanders ablegen), `--frist <Sekunden>` (nur `aktualisieren`).

Die Markdown-Dateien sind die einzige Wahrheit; der Index ist abgeleitet und jederzeit
löschbar. Ohne `BRAIN_ROOT` tut das Skript nichts (Exit 2): Es rät keinen Pfad.
Mit `BRAIN_ROOTS` stehen auch die Team-Wurzeln im Index (nur gelesen).
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "lib"))

import kitconfig  # noqa: E402
from index import BrainIndex, IndexFehler, fts5_verfuegbar  # noqa: E402

DEFEKT = ("malformed", "not a database", "Schema veraltet", "disk image", "no such table")


def _zeige(titel: str, erg: dict) -> None:
    print(f"{titel}: {erg['neu']} neu, {erg['geaendert']} geändert, {erg['entfernt']} entfernt, "
          f"{erg['unveraendert']} unverändert"
          + ("" if erg["vollstaendig"] else " — NICHT vollständig (Frist abgelaufen)"))


def aktualisiere_heilend(idx: BrainIndex, frist_s: float | None) -> dict:
    """Aktualisiert; ist die Datei defekt, wird der Index gelöscht und neu gebaut."""
    try:
        return idx.aktualisiere(frist_s=frist_s)
    except IndexFehler as e:
        if any(w in str(e) for w in DEFEKT):
            print(f"Index defekt ({e}); wird neu gebaut.", file=sys.stderr)
            return idx.neu_bauen(frist_s=frist_s)
        raise


def main(argv: list[str]) -> int:
    args = list(argv)

    def option(name: str) -> str | None:
        if name in args:
            i = args.index(name)
            if i + 1 >= len(args):
                print(f"{name} braucht einen Wert")
                raise SystemExit(2)
            wert = args[i + 1]
            del args[i:i + 2]
            return wert
        return None

    root = option("--root")
    ordner = option("--ordner")
    frist = option("--frist")
    als_json = "--json" in args
    args = [a for a in args if a != "--json"]
    if root:
        os.environ["BRAIN_ROOT"] = root
    if len(args) != 1 or args[0] not in ("bauen", "aktualisieren", "status", "pruefen", "loeschen"):
        print(__doc__)
        return 2
    wurzeln = kitconfig.alle_wurzeln()
    if not wurzeln:
        print("BRAIN_ROOT ist nicht gesetzt oder kein Ordner (oder --root zeigt ins Leere).")
        return 2
    if not fts5_verfuegbar() and args[0] in ("bauen", "aktualisieren"):
        print("Diese SQLite-Fassung hat kein FTS5: Der Index ist nicht möglich, die Dateisuche läuft weiter.")
        return 2
    idx = BrainIndex(wurzeln, ordner)
    befehl = args[0]
    try:
        if befehl == "bauen":
            t0 = time.perf_counter()
            _zeige("Neu gebaut", idx.neu_bauen())
            print(f"{time.perf_counter() - t0:.1f} s, {idx.datei}")
        elif befehl == "aktualisieren":
            _zeige("Aktualisiert", aktualisiere_heilend(idx, float(frist) if frist else None))
        elif befehl == "loeschen":
            print("Index gelöscht." if idx.loesche() else "Es gab keinen Index.")
        elif befehl == "pruefen":
            befunde = idx.pruefe() if idx.datei.is_file() else ["kein Index vorhanden"]
            for b in befunde:
                print(b)
            print("Index und Dateien stimmen überein." if not befunde else f"{len(befunde)} Abweichung(en).")
            return 1 if befunde else 0
        else:
            info = idx.status()
            if als_json:
                print(json.dumps(info, ensure_ascii=False, indent=2))
            elif not info["vorhanden"]:
                print(f"Kein Index ({info['datei']}). Anlegen: /index bauen. FTS5: "
                      f"{'ja' if info['fts5'] else 'nein'}")
            else:
                a = info.get("abweichung") or {}
                print(f"Index: {info['datei']}\n  {info.get('nodes', '?')} Nodes, {info.get('kanten', '?')} Kanten, "
                      f"{info.get('bytes', 0) / 1024:.0f} KB, gebaut {info.get('gebaut_am')}")
                if info.get("defekt"):
                    print(f"  DEFEKT: {info['defekt']} — /index bauen")
                elif a and (a["neu"] or a["geaendert"] or a["entfernt"] or a["wurzeln_geaendert"]):
                    print(f"  nicht frisch: {a['neu']} neu, {a['geaendert']} geändert, {a['entfernt']} entfernt "
                          "(der Hook zieht das beim nächsten Prompt nach)")
                else:
                    print("  frisch: stimmt mit den Dateien überein")
    except IndexFehler as e:
        print(f"Index-Fehler: {e}")
        return 1
    return 0


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    raise SystemExit(main(sys.argv[1:]))

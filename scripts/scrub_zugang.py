"""Rechenkern von `scrub-check.sh`: Begriffe und Zugangsmuster in EINEM Durchlauf.

    git ls-files -z ... | python scripts/scrub_zugang.py --dateien [--begriffe <datei>]
    python scripts/scrub_zugang.py --historie [--begriffe <datei>]

`<datei>` enthält die Begriffe, NUL-getrennt (die Auswahl und Bereinigung der Liste macht das
Shell-Skript). Die Zugangsmuster stehen nicht hier: Gefunden wird, was
`plugins/brain-kit/lib/mask.py` schwärzen würde (`finde_zugaenge`), das Gate und die
Maskierung benutzen also dieselben Regeln. Ein Prozess je Datei und je Begriff war unter
Windows zu langsam (Minuten); hier ist es ein Durchlauf.

Begriffe sind Namen, keine Muster: wörtlich, ohne Beachtung der Groß-/Kleinschreibung.
Ausgabe wie immer ohne den gefundenen Text:

    BEGRIFF Nr. 3  <datei>  Zeile 7        (oder: ... (Dateiname))
    SECRET  <datei>  Zeile 3,7
    HISTORIE  Begriff Nr. 3  Commit abc1234
    HISTORIE  Zugangsmuster  Commit abc1234
    #STAT <geprüfte Dateien> <Binärdateien> <UTF-16-Dateien>     (nur bei --dateien)

Eine Zeile mit der Marke `scrub-ok` gilt bei den Zugangsmustern als bekanntes Beispiel;
Begriffe überspringt die Marke nie. Exit 1 bei Treffern.
"""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "plugins" / "brain-kit" / "lib"))

from mask import finde_zugaenge  # noqa: E402

MARKE = "scrub-ok"
SELBST = "scripts/scrub-check.sh"


def lade_begriffe(datei: str | None) -> list[re.Pattern[str]]:
    if not datei:
        return []
    roh = Path(datei).read_bytes().decode("utf-8", errors="replace")
    return [re.compile(re.escape(b), re.I) for b in roh.split("\0") if b]


def lies_text(roh: bytes) -> tuple[str | None, bool]:
    """(Text, war UTF-16). Text None bei Binärdateien (NUL-Bytes ohne UTF-16-BOM)."""
    if roh.startswith((b"\xff\xfe", b"\xfe\xff")):
        return roh.decode("utf-16", errors="replace"), True
    if b"\x00" in roh:
        return None, False
    return roh.decode("utf-8-sig", errors="replace"), False


def zugang_zeilen(text: str) -> list[int]:
    """Zeilen mit Zugangsmuster, ohne die als Beispiel markierten."""
    zeilen = text.splitlines()
    return [n for n in finde_zugaenge(text)
            if not (0 < n <= len(zeilen) and MARKE in zeilen[n - 1])]


def begriff_zeilen(text: str, muster: re.Pattern[str]) -> list[int]:
    return sorted({text.count("\n", 0, m.start()) + 1 for m in muster.finditer(text)})


def dateien(begriffe: list[re.Pattern[str]]) -> int:
    treffer = anzahl = binaer = utf16 = 0
    for name in sys.stdin.buffer.read().split(b"\0"):
        if not name:
            continue
        datei = name.decode("utf-8", errors="replace")
        if datei == SELBST:
            continue
        try:
            roh = Path(datei).read_bytes()
        except OSError:
            continue  # gelöscht, aber noch im Index
        anzahl += 1
        for nr, muster in enumerate(begriffe, 1):
            if muster.search(datei):
                print(f"BEGRIFF Nr. {nr}  {datei}  (Dateiname)")
                treffer = 1
        text, war16 = lies_text(roh)
        if text is None:
            binaer += 1
            continue
        utf16 += war16
        for nr, muster in enumerate(begriffe, 1):
            zeilen = begriff_zeilen(text, muster)
            if zeilen:
                print(f"BEGRIFF Nr. {nr}  {datei}  Zeile {','.join(map(str, zeilen))}")
                treffer = 1
        zeilen = zugang_zeilen(text)
        if zeilen:
            print(f"SECRET  {datei}  Zeile {','.join(map(str, zeilen))}")
            treffer = 1
    print(f"#STAT {anzahl} {binaer} {utf16}")
    return treffer


def historie(begriffe: list[re.Pattern[str]]) -> int:
    """Alle Commits aller Zweige, einmal durchgelesen: Begriffe in hinzugefügten ODER
    entfernten Zeilen (wie `git log -G`), Zugangsmuster in hinzugefügten."""
    proc = subprocess.run(
        ["git", "-c", "core.quotepath=off", "log", "--all", "-p", "-U0", "--no-color", "--no-ext-diff",
         "--format=@@COMMIT@@%h"],
        capture_output=True, check=False)
    if proc.returncode != 0:
        return 0  # kein Verlauf
    commits: list[tuple[str, str, str]] = []  # (Kürzel, geänderter Text, hinzugefügter Text)
    kuerzel, geaendert, neu = "", [], []

    def abschliessen() -> None:
        if kuerzel:
            commits.append((kuerzel, "\n".join(geaendert), "\n".join(neu)))

    for roh in proc.stdout.decode("utf-8", errors="replace").splitlines():
        if roh.startswith("@@COMMIT@@"):
            abschliessen()
            kuerzel, geaendert, neu = roh[len("@@COMMIT@@"):], [], []
        elif roh.startswith(("+++", "---")):
            geaendert.append(roh[3:])  # Dateipfade zählen für Begriffe mit
        elif roh[:1] in ("+", "-"):
            geaendert.append(roh[1:])
            if roh[0] == "+" and MARKE not in roh:
                neu.append(roh[1:])
    abschliessen()
    treffer = 0
    for nr, muster in enumerate(begriffe, 1):
        for k, text, _ in commits:
            if muster.search(text):
                print(f"HISTORIE  Begriff Nr. {nr}  Commit {k}")
                treffer = 1
    for k, _, neu_text in commits:
        if neu_text and finde_zugaenge(neu_text):
            print(f"HISTORIE  Zugangsmuster  Commit {k}")
            treffer = 1
    return treffer


def main(argv: list[str]) -> int:
    args = list(argv)
    liste = None
    if "--begriffe" in args:
        i = args.index("--begriffe")
        liste = args[i + 1] if i + 1 < len(args) else None
        del args[i:i + 2]
    begriffe = lade_begriffe(liste)
    if args == ["--dateien"]:
        return dateien(begriffe)
    if args == ["--historie"]:
        return historie(begriffe)
    print(__doc__)
    return 2


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", newline="\n")
    except Exception:
        pass
    raise SystemExit(main(sys.argv[1:]))

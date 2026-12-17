"""Prüft einen Node, bevor er in einen gemeinsamen Bestand wandert.

    python promote_check.py <node.md> [--root <BRAIN_ROOT>]

Gibt Befunde mit Zeilennummern aus, nie den gefundenen Wert: Die Ausgabe landet in einem
Chat und soll selbst nichts verraten. Exit 0 = sauber, 1 = Befunde, 2 = Aufruffehler.

Geprüft wird auf
  - Begriffe aus `<root>/.scrub-terms`, mit derselben Wortlogik wie die Maskierung
    (`lib/mask.py`: ohne Beachtung der Groß-/Kleinschreibung, Leerzeichen, Bindestrich und
    Unterstrich austauschbar, kurze Begriffe nur als ganzes Wort). Fehlt die Liste oder ist
    sie leer, ist das selbst ein Befund: "sauber" ohne Liste wäre eine Lüge,
  - Schlüsselmuster (dieselben wie beim Erfassen, `lib/mask.py`, auch mehrzeilige),
  - absolute Benutzerpfade, Mailadressen und Hostnamen mit interner Endung,
  - fehlende Pflichtfelder im Kopf,
  - eine gültige menschliche Prüfung: `reviewed_by` (ein Mensch, kein Agent) und
    `reviewed_at`, nicht vor der letzten Änderung des Nodes.
`<root>` ist `--root`, sonst `BRAIN_ROOT`.
"""
from __future__ import annotations

import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "lib"))

import nodekopf  # noqa: E402
from mask import finde_begriffe, finde_zugaenge, lade_sperrliste  # noqa: E402

PFLICHT = ("name", "description", "type", "tags")

_PFAD = re.compile(r"[A-Za-z]:[\\/]+Users[\\/]+[^\s\\/]+|(?<![\w.])/(?:Users|home)/[^\s/]+")
_MAIL = re.compile(r"[\w.+\-]+@[\w\-]+(?:\.[\w\-]+)+")
_HOST = re.compile(r"\b[\w\-]+(?:\.[\w\-]+)*\.(?:lan|intern|internal|corp|local|home|localdomain)\b", re.I)
# Plausibilitätsprüfung, kein Beweis: Ein Agent trägt sich nicht als Prüfer ein.
_KEIN_MENSCH = re.compile(r"claude|anthropic|agent|\bbot\b|llm|gpt|assistant|\bk?ki\b|\bai\b", re.I)


def pruefe(datei: Path, root: Path | None) -> list[str]:
    text = datei.read_text(encoding="utf-8", errors="replace")
    befunde: list[str] = []

    try:
        begriffe = lade_sperrliste(root)
    except ValueError as e:
        return [f"Sperrliste unlesbar ({e}): Prüfung nicht möglich"]
    if not begriffe:
        befunde.append("keine Sperrliste geladen (.scrub-terms fehlt oder ist leer, "
                       "BRAIN_ROOT/--root prüfen): ohne sie ist 'sauber' nicht belegt")
    # Begriffe und Zugangsmuster über den ganzen Text (mehrzeilige Treffer, Begriffe über einen
    # Zeilenumbruch), je mit der Funktion aus der Maskierung: ein Wortlaut, eine Wortlogik.
    for i, zeile in finde_begriffe(text, begriffe):
        befunde.append(f"Zeile {zeile}: Begriff Nr. {i} der Sperrliste")
    for zeile in finde_zugaenge(text):
        befunde.append(f"Zeile {zeile}: sieht nach einem Zugang aus")
    for nr, zeile in enumerate(text.splitlines(), 1):
        if _PFAD.search(zeile):
            befunde.append(f"Zeile {nr}: absoluter Benutzerpfad")
        if _MAIL.search(zeile):
            befunde.append(f"Zeile {nr}: Mailadresse")
        if _HOST.search(zeile):
            befunde.append(f"Zeile {nr}: Hostname mit interner Endung")

    felder, _ = nodekopf.parse(text)
    if felder is None:
        befunde.append("Kopf: kein Frontmatter")
    else:
        for name in PFLICHT:
            if not nodekopf.feld(felder, name):
                befunde.append(f"Kopf: Feld '{name}' fehlt")
        if not nodekopf.feld(felder, "date", "timestamp"):
            befunde.append("Kopf: Feld 'date' fehlt")
        von = str(nodekopf.feld(felder, "reviewed_by") or "")
        gilt, grund = nodekopf.pruefung_gilt(
            von, nodekopf.feld(felder, "reviewed_at"),
            nodekopf.feld(felder, "modified", "date", "timestamp"))
        if not gilt:
            befunde.append(f"Prüfung: {grund}")
        elif _KEIN_MENSCH.search(von):
            befunde.append("Prüfung: reviewed_by nennt keinen Menschen")
    return befunde


def main(argv: list[str]) -> int:
    root_roh = None
    args = list(argv)
    if "--root" in args:
        i = args.index("--root")
        if i + 1 >= len(args):
            print("--root braucht einen Pfad")
            return 2
        root_roh = args[i + 1]
        del args[i:i + 2]
    root_roh = root_roh or os.environ.get("BRAIN_ROOT")
    if len(args) != 1:
        print(__doc__)
        return 2
    datei = Path(args[0])
    if not datei.is_file():
        print(f"Datei nicht gefunden: {datei}")
        return 2
    root = Path(os.path.expanduser(root_roh)) if root_roh else None
    befunde = pruefe(datei, root)
    for b in befunde:
        print(b)
    print(f"{len(befunde)} Befund(e)." if befunde else "sauber")
    return 1 if befunde else 0


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    raise SystemExit(main(sys.argv[1:]))

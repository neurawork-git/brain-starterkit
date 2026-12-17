"""Prüftor der Verdichtung: Vorschläge unter `_vorschlaege/` annehmen oder verwerfen.

    python vorschlag.py liste
    python vorschlag.py zeige <slug>
    python vorschlag.py annehmen <slug>
    python vorschlag.py verwerfen <slug> [Grund ...]

Mit `BRAIN_KIT_VERDICHTEN=pruefen` schreibt die Verdichtung neue und geänderte Nodes nicht in
den Graphen, sondern als Vorschlag nach `<BRAIN_ROOT>/_vorschlaege/<slug>/`:

    <slug>.md        der vollständige Node (bei einer Änderung: die ganze neue Fassung)
    PRUEFUNG.md      Quelle, Art (neu | Änderung an ...), Begründung, Konfidenz, Indexzeile

Der Ordner `_vorschlaege/` wird von Suche, Einspielen, Linkprüfung und `check.py` übersprungen:
Ein Vorschlag wirkt erst, wenn ein Mensch ihn annimmt. `annehmen` legt den Node im Typ-Ordner
ab (bei einer Änderung ersetzt es die bestehende Datei und hebt die alte Fassung auf) und
verschiebt den Vorschlag nach `_vorschlaege/_angenommen/`; `verwerfen` verschiebt ihn nach
`_vorschlaege/_verworfen/`. Gelöscht wird nichts. Ein Node, der wie ein Zugang aussieht oder
einen Begriff der Sperrliste enthält, wird nicht angenommen.
"""
from __future__ import annotations

import shutil
import sys
from datetime import datetime
from pathlib import Path

PLUGIN = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PLUGIN / "lib"))

import kitconfig  # noqa: E402
import nodekopf  # noqa: E402
from brain_graph import knoten_dateien, norm  # noqa: E402
from mask import lade_sperrliste, maskiere  # noqa: E402

ORDNER = {"claim": "claims", "feedback": "feedback", "reference": "references", "entity": "entities",
          "project": "projects", "source": "sources", "decision": "decisions"}
VORSCHLAEGE = "_vorschlaege"


def _vorschlag_ordner(root: Path, slug: str) -> Path:
    if "/" in slug or "\\" in slug or slug.startswith((".", "_")) or not slug:
        raise ValueError(f"ungültiger Slug: {slug!r}")
    return root / VORSCHLAEGE / slug


def lies_pruefung(ordner: Path) -> dict[str, str]:
    felder: dict[str, str] = {}
    try:
        text = (ordner / "PRUEFUNG.md").read_text(encoding="utf-8")
    except OSError:
        return felder
    for zeile in text.splitlines():
        name, sep, wert = zeile.partition(":")
        if sep and name.strip().lower() in ("quelle", "art", "begründung", "konfidenz", "indexzeile"):
            felder[name.strip().lower()] = wert.strip()
    return felder


def liste(root: Path) -> list[str]:
    basis = root / VORSCHLAEGE
    if not basis.is_dir():
        return []
    zeilen = []
    for ordner in sorted(p for p in basis.iterdir() if p.is_dir() and not p.name.startswith("_")):
        f = lies_pruefung(ordner)
        zeilen.append(f"{ordner.name} — {f.get('art', '?')} (Konfidenz {f.get('konfidenz', '?')})")
    return zeilen


def finde_bestehenden(root: Path, slug: str) -> Path | None:
    for pfad in knoten_dateien(root):
        if norm(pfad.stem) == norm(slug):
            return pfad
    return None


def annehmen(root: Path, slug: str) -> str:
    ordner = _vorschlag_ordner(root, slug)
    datei = ordner / f"{slug}.md"
    if not datei.is_file():
        raise FileNotFoundError(f"Kein Vorschlag {slug}")
    text = datei.read_text(encoding="utf-8")
    felder, _ = nodekopf.parse(text)
    if felder is None:
        raise ValueError("Der Vorschlag hat keinen Kopf (Frontmatter)")
    typ = str(nodekopf.feld(felder, "type") or "")
    if typ not in ORDNER:
        raise ValueError(f"Unbekannter Typ {typ!r}; erlaubt: {', '.join(ORDNER)}")
    if maskiere(text, lade_sperrliste(root)) != text:
        raise ValueError("Der Vorschlag sieht nach einem Zugang aus oder enthält einen gesperrten "
                         "Begriff: nicht angenommen. Entferne die Stelle und nimm erneut an.")
    stempel = datetime.now().strftime("%Y%m%d-%H%M%S")
    ablage = root / VORSCHLAEGE / "_angenommen" / f"{slug}-{stempel}"
    ablage.parent.mkdir(parents=True, exist_ok=True)
    ziel = finde_bestehenden(root, slug)
    if ziel is not None:
        ablage.mkdir()
        shutil.copy2(ziel, ablage / "vorher.md")  # die alte Fassung bleibt erhalten
    else:
        ziel = root / ORDNER[typ] / f"{slug}.md"
        ziel.parent.mkdir(parents=True, exist_ok=True)
    ziel.write_text(text, encoding="utf-8", newline="\n")
    if ablage.exists():
        for kind in ordner.iterdir():
            shutil.move(str(kind), str(ablage / kind.name))
        ordner.rmdir()
    else:
        shutil.move(str(ordner), str(ablage))
    return str(ziel)


def verwerfen(root: Path, slug: str, grund: str = "") -> str:
    ordner = _vorschlag_ordner(root, slug)
    if not ordner.is_dir():
        raise FileNotFoundError(f"Kein Vorschlag {slug}")
    ablage = root / VORSCHLAEGE / "_verworfen" / f"{slug}-{datetime.now():%Y%m%d-%H%M%S}"
    ablage.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(ordner), str(ablage))
    if grund:
        (ablage / "GRUND.md").write_text(grund + "\n", encoding="utf-8")
    return str(ablage)


def main(argv: list[str]) -> int:
    root = kitconfig.brain_root()
    if root is None:
        print("BRAIN_ROOT ist nicht gesetzt oder kein Ordner.")
        return 1
    if not argv:
        print(__doc__)
        return 2
    befehl, args = argv[0], argv[1:]
    try:
        if befehl == "liste":
            zeilen = liste(root)
            print("\n".join(zeilen) if zeilen else "Keine offenen Vorschläge.")
        elif befehl == "zeige" and args:
            ordner = _vorschlag_ordner(root, args[0])
            for name in ("PRUEFUNG.md", f"{args[0]}.md"):
                print(f"===== {name} =====")
                print((ordner / name).read_text(encoding="utf-8"))
            bestehend = finde_bestehenden(root, args[0])
            if bestehend:
                print(f"(Änderung: ersetzt {bestehend.relative_to(root)})")
        elif befehl == "annehmen" and args:
            f = lies_pruefung(_vorschlag_ordner(root, args[0]))
            ziel = annehmen(root, args[0])
            print(f"angenommen: {ziel}")
            if f.get("indexzeile"):
                print(f"Indexzeile für MEMORY.md: {f['indexzeile']}")
        elif befehl == "verwerfen" and args:
            print(f"verworfen: {verwerfen(root, args[0], ' '.join(args[1:]))}")
        else:
            print(__doc__)
            return 2
    except (ValueError, FileNotFoundError, OSError) as e:
        print(f"Fehler: {e}")
        return 1
    return 0


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    raise SystemExit(main(sys.argv[1:]))

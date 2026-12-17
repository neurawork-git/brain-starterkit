"""Prüft einen Brain-Vault: Kopf, Pflichtfelder, Linkziele, Waisen, Fälliges.

    python check.py <vault>                    # Struktur prüfen
    python check.py <vault> --faellig          # Fälliges und Abgelaufenes auflisten
    python check.py <vault> --faellig --heute 2027-01-01
    python check.py <vault> --index            # SQLite-Index (.index/) gegen die Dateien prüfen
    python check.py --selftest

Ohne Pfad gilt `$BRAIN_ROOT`, sonst das aktuelle Verzeichnis.

Nur Standardbibliothek, kein pyyaml. Gelesen werden beide Kopfformen: die flache der
Konvention (`type`, `tags`, `date` ganz oben) und das native Format von Claude Code
(alles außer `name` und `description` eingerückt unter `metadata:`, `timestamp` statt
`date`).

Übersprungen werden Punktordner und -dateien (`.daily`, `.dream`, `.inject-log`), Ordner und
Dateien, die mit `_` beginnen (`decisions/_queue.md`, `_vorschlaege/`), `templates/` sowie die
Indexdateien `MEMORY.md` und `INDEX.md`. Als Linkziel sind Indexdateien gültig, als Anbindung
zählen sie nicht: Sie verlinken fast alles und würden jede Waise übertünchen. Ein Link auf
sich selbst bindet ebenfalls nicht an.

Geprüft wird auch die Größe von `MEMORY.md`: Claude Code lädt nur die ersten 200 Zeilen oder
25 KB (https://code.claude.com/docs/en/memory), der Rest fehlt still.

Das Skript findet formale Fehler. Widersprüche und Dubletten findet es nicht, die
braucht ein Urteil: dafür gibt es `/dream`.
"""
from __future__ import annotations

import os
import re
import sys
from datetime import datetime
from pathlib import Path

PFLICHT = ("name", "description", "type", "tags")
# Die sieben Knotentypen der Ontologie (docs/ontologie.md). Eine Liste, auch für den Test der Doku.
TYPEN = ("claim", "feedback", "reference", "entity", "project", "source", "decision")
DATUMSFELDER = ("valid_from", "review_after", "invalid_at", "sunset", "reviewed_at")
# Grenze der geladenen Indexdatei, Quelle: https://code.claude.com/docs/en/memory
# (25 KB = 25 * 1024 Byte; derselbe Wert wie in plugins/brain-kit/lib/kitconfig.py)
MEMORY_MAX_ZEILEN = 200
MEMORY_MAX_BYTES = 25 * 1024
TAGS_MIN, TAGS_MAX = 4, 8

# Das unsichtbare Zeichen vor "---" ist ein BOM (﻿): Dateien aus manchen
# Windows-Editoren beginnen damit, und ohne die Toleranz gälte so eine Datei fälschlich
# als "kein Frontmatter" — genau der stille Ausfall, den dieses Skript finden soll.
FM = re.compile(r"\A﻿?---[ \t]*\r?\n(.*?)\r?\n---", re.S)
LINK = re.compile(r"\[\[([^\]|#]+)")
CODE = re.compile(r"```.*?```|`[^`\n]*`", re.S)
ISO = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def norm(raw: str) -> str:
    """Vergleichsschlüssel wie `brain_graph.norm`: letztes Pfadsegment, klein, `-` = `_`."""
    return raw.strip().split("/")[-1].strip().lower().replace("-", "_")


# --- minimaler Kopfleser (derselbe Wortlaut wie plugins/brain-kit/lib/nodekopf.py) -----

def _unquote(wert: str) -> str:
    wert = wert.strip()
    if len(wert) >= 2 and wert[0] == wert[-1] and wert[0] in "\"'":
        return wert[1:-1].replace('\\"', '"') if wert[0] == '"' else wert[1:-1].replace("''", "'")
    return re.split(r"\s+#", wert, maxsplit=1)[0].strip()


def _skalar(wert: str):
    wert = wert.strip()
    if wert.startswith("[") and wert.endswith("]"):
        return [_unquote(t) for t in wert[1:-1].split(",") if t.strip()]
    return _unquote(wert)


def _einzug(zeile: str) -> int:
    return len(zeile) - len(zeile.lstrip(" \t"))


def _mapping(zeilen: list[str], i: int, einzug: int):
    ergebnis: dict = {}
    while i < len(zeilen):
        zeile = zeilen[i]
        if not zeile.strip() or zeile.lstrip().startswith("#"):
            i += 1
            continue
        ind = _einzug(zeile)
        if ind < einzug:
            break
        if ind > einzug or zeile.lstrip().startswith("- "):
            i += 1
            continue
        schluessel, doppelpunkt, rest = zeile.strip().partition(":")
        i += 1
        if not doppelpunkt:
            continue
        schluessel, rest = schluessel.strip().strip("\"'"), rest.strip()
        if re.fullmatch(r"[>|][+\-]?\d?", rest):
            wert_zeilen = []
            while i < len(zeilen) and (not zeilen[i].strip() or _einzug(zeilen[i]) > einzug):
                wert_zeilen.append(zeilen[i].strip())
                i += 1
            ergebnis[schluessel] = (" ".join(z for z in wert_zeilen if z) if rest[0] == ">"
                                    else "\n".join(wert_zeilen)).strip()
            continue
        if rest:
            ergebnis[schluessel] = _skalar(rest)
            continue
        j = i
        while j < len(zeilen) and (not zeilen[j].strip() or zeilen[j].lstrip().startswith("#")):
            j += 1
        if j >= len(zeilen) or (_einzug(zeilen[j]) <= einzug and not zeilen[j].lstrip().startswith("- ")):
            ergebnis[schluessel] = ""
        elif zeilen[j].lstrip().startswith("- "):
            eintraege = []
            while j < len(zeilen):
                z = zeilen[j]
                if not z.strip():
                    j += 1
                    continue
                if not z.lstrip().startswith("- ") or _einzug(z) < einzug:
                    break
                eintraege.append(_unquote(z.lstrip()[2:]))
                j += 1
            ergebnis[schluessel], i = eintraege, j
        else:
            ergebnis[schluessel], i = _mapping(zeilen, j, _einzug(zeilen[j]))
    return ergebnis, i


def feld(felder: dict, *namen: str):
    """Erster nicht leere Wert: oben, sonst unter `metadata:`."""
    meta = felder.get("metadata") if isinstance(felder.get("metadata"), dict) else {}
    for name in namen:
        for quelle in (felder, meta):
            wert = quelle.get(name)
            if wert not in (None, "", []):
                return wert
    return ""


def lies(pfad: Path) -> tuple[dict | None, set[str]]:
    """Kopffelder und Linkziele einer Datei. Kein Kopf -> (None, Links).

    Links in Code (Blöcke und Inline) zählen nicht: In einer Erklärung stehen Beispiele
    wie `[[mein-node]]`, und die sind keine Kanten.
    """
    text = pfad.read_text(encoding="utf-8-sig", errors="replace")
    treffer = FM.match(text.lstrip("﻿"))
    rumpf = text[treffer.end():] if treffer else text
    ziele = {z.strip().split("/")[-1] for z in LINK.findall(CODE.sub("", rumpf))}
    if not treffer:
        return None, ziele
    felder, _ = _mapping(treffer.group(1).splitlines(), 0, 0)
    return felder, ziele


# --- Auswahl der Dateien --------------------------------------------------------------

def _relevant(wurzel: Path, p: Path) -> bool:
    teile = p.relative_to(wurzel).parts
    return not (any(t.startswith(".") for t in teile) or any(t.startswith("_") for t in teile[:-1]))


def _ist_node(wurzel: Path, p: Path) -> bool:
    teile = p.relative_to(wurzel).parts
    return not (p.name.startswith("_") or p.name in ("MEMORY.md", "INDEX.md")
                or "templates" in teile[:-1])


def alle_dateien(wurzel: Path) -> list[Path]:
    return sorted(p for p in wurzel.rglob("*.md") if _relevant(wurzel, p))


def als_liste(wert) -> list[str]:
    if isinstance(wert, list):
        return [str(w) for w in wert if str(w).strip()]
    return [wert.strip()] if isinstance(wert, str) and wert.strip() else []


def datum_gueltig(wert: str) -> bool:
    if not ISO.match(wert):
        return False
    try:
        datetime.strptime(wert, "%Y-%m-%d")
    except ValueError:
        return False
    return True


# --- Prüfung ---------------------------------------------------------------------------

def pruefung_gilt(geprueft_von: str, geprueft_am: str, geaendert: str) -> tuple[bool, str]:
    """(gilt, Grund) — derselbe Wortlaut wie `nodekopf.pruefung_gilt` im Plugin.

    Eine menschliche Prüfung zählt nur, wenn `reviewed_at` ein Datum ist und nicht VOR der
    letzten inhaltlichen Änderung liegt (`modified`, sonst `date`)."""
    if not str(geprueft_von or "").strip():
        return False, "keine Prüfung eingetragen (reviewed_by fehlt)"
    am = str(geprueft_am or "").strip()[:10]
    if not datum_gueltig(am):
        return False, "reviewed_at fehlt oder ist kein Datum (JJJJ-MM-TT)"
    stand = str(geaendert or "").strip()[:10]
    if datum_gueltig(stand) and am < stand:
        return False, f"reviewed_at {am} liegt vor der letzten Änderung {stand}: erneut prüfen"
    return True, ""


def memory_befund(wurzel: Path) -> str:
    """Meldung, wenn MEMORY.md länger ist, als Claude Code lädt. Leer, wenn alles passt."""
    try:
        daten = (wurzel / "MEMORY.md").read_bytes()
    except OSError:
        return ""
    zeilen = daten.count(b"\n") + (1 if daten and not daten.endswith(b"\n") else 0)
    grund = []
    if zeilen > MEMORY_MAX_ZEILEN:
        grund.append(f"{zeilen} Zeilen (Grenze {MEMORY_MAX_ZEILEN})")
    if len(daten) > MEMORY_MAX_BYTES:
        grund.append(f"{len(daten) / 1024:.1f} KB (Grenze {MEMORY_MAX_BYTES // 1024} KB)")
    if not grund:
        return ""
    return ("MEMORY.md: " + ", ".join(grund) + " — Claude Code lädt nur den Anfang, der Rest "
            "fehlt still (https://code.claude.com/docs/en/memory); Sektionen nach "
            "topics/<thema>/INDEX.md auslagern")


def pruefe(wurzel: Path) -> list[str]:
    dateien = alle_dateien(wurzel)
    if not dateien:
        return [f"{wurzel}: keine .md-Dateien gefunden"]

    # Gültige Linkziele: jede Markdown-Datei, auch MEMORY.md, INDEX.md und `_`-Dateien.
    ziele_gueltig = {norm(p.stem) for p in dateien}
    knoten = [p for p in dateien if _ist_node(wurzel, p)]
    knoten_namen = {norm(p.stem) for p in knoten}
    befunde: list[str] = []
    ausgehend: dict[str, set[str]] = {}
    eingehend: set[str] = set()

    memory = memory_befund(wurzel)
    if memory:
        befunde.append(memory)
    je_name: dict[str, list[Path]] = {}
    for p in knoten:
        je_name.setdefault(norm(p.stem), []).append(p)
    for name, pfade in sorted(je_name.items()):
        if len(pfade) > 1:
            orte = ", ".join(str(q.relative_to(wurzel)).replace("\\", "/") for q in pfade)
            befunde.append(f"{name}: Dateiname kommt mehrfach vor ({orte}) — Links und `superseded_by` "
                           f"treffen nur eine davon; benenne sie um")

    for p in knoten:
        rel = p.relative_to(wurzel)
        felder, ziele = lies(p)
        if felder is None:
            befunde.append(f"{rel}: kein Frontmatter — für Suche und Injektion unsichtbar")
            continue
        for name in PFLICHT:
            if not feld(felder, name):
                befunde.append(f"{rel}: Feld '{name}' fehlt")
        if not feld(felder, "date", "timestamp"):
            befunde.append(f"{rel}: Feld 'date' fehlt")
        name = str(felder.get("name") or "")
        # Beide Schreibweisen gelten: "mein-node" und "claims/mein-node".
        if name and name.split("/")[-1] != p.stem:
            befunde.append(f"{rel}: name '{name}' weicht vom Dateinamen ab")
        tags = als_liste(feld(felder, "tags"))
        if tags and not TAGS_MIN <= len(tags) <= TAGS_MAX:
            befunde.append(f"{rel}: {len(tags)} Tags, die Konvention verlangt {TAGS_MIN}–{TAGS_MAX}")
        if str(feld(felder, "type")).strip().lower() == "decision" and not feld(felder, "status"):
            befunde.append(f"{rel}: decision ohne 'status' (proposed oder accepted)")
        for df in ("date", "modified"):
            wert = str(feld(felder, df)).strip()
            if wert and not datum_gueltig(wert[:10]):
                befunde.append(f"{rel}: {df} '{wert}' beginnt nicht mit einem Datum (JJJJ-MM-TT)")
        for df in DATUMSFELDER:
            wert = str(feld(felder, df))
            if wert and not datum_gueltig(wert):
                befunde.append(f"{rel}: {df} '{wert}' ist kein Datum (JJJJ-MM-TT)")
        ab = str(feld(felder, "valid_from", )).strip()
        bis = str(feld(felder, "invalid_at", "sunset")).strip()
        if datum_gueltig(ab) and datum_gueltig(bis) and bis <= ab:
            befunde.append(f"{rel}: invalid_at {bis} liegt nicht nach valid_from {ab}")
        nachfolger = str(feld(felder, "superseded_by")).strip()
        if nachfolger and norm(nachfolger) not in knoten_namen:
            befunde.append(f"{rel}: superseded_by [[{nachfolger}]] zeigt auf keinen Node")
        elif nachfolger and norm(nachfolger) == norm(p.stem):
            befunde.append(f"{rel}: superseded_by zeigt auf den Node selbst")
        # Herkunft und Prüfstand: nur melden, was eingetragen und fehlerhaft ist. Ob ein Node
        # geprüft SEIN MUSS, entscheidet der gemeinsame Bestand (promote_check.py).
        if feld(felder, "reviewed_by") or feld(felder, "reviewed_at"):
            gilt, grund = pruefung_gilt(feld(felder, "reviewed_by"), feld(felder, "reviewed_at"),
                                        feld(felder, "modified", "date", "timestamp"))
            if not gilt:
                befunde.append(f"{rel}: Prüfung gilt nicht — {grund}")
        quellen = feld(felder, "sources")
        if quellen and not als_liste(quellen):
            befunde.append(f"{rel}: sources ist leer oder keine Liste")
        eigener = norm(p.stem)
        echte = {norm(z) for z in ziele} & knoten_namen
        echte.discard(eigener)  # ein Link auf sich selbst bindet nicht an
        ausgehend[p.stem] = echte
        eingehend |= echte
        for ziel in sorted(z for z in ziele if norm(z) not in ziele_gueltig):
            befunde.append(f"{rel}: toter Link [[{ziel}]]")

    for stem, ziele in ausgehend.items():
        if not ziele and norm(stem) not in eingehend:
            befunde.append(f"{stem}: Waise — weder ein- noch ausgehende Kante")
    return befunde


def typ_hinweise(wurzel: Path) -> list[str]:
    """Hinweise (keine Fehler) auf Nodes, deren `type` nicht zu den sieben gehört.

    Groß/Klein ist egal. Ein eigener Typ ist erlaubt, siehe docs/ontologie.md, Abschnitt
    „Eigene Typen ergänzen"; der Hinweis soll nur Tippfehler und Altlasten sichtbar machen."""
    hinweise: list[str] = []
    for p in alle_dateien(wurzel):
        if not _ist_node(wurzel, p):
            continue
        felder, _ = lies(p)
        if felder is None:
            continue
        typ = str(feld(felder, "type")).strip()
        if typ and typ.lower() not in TYPEN:
            hinweise.append(f"{p.relative_to(wurzel)}: Hinweis: type '{typ}' gehört nicht zu den sieben "
                            f"Typen ({', '.join(TYPEN)}) — siehe docs/ontologie.md")
    return hinweise


def pruefe_index(wurzel: Path) -> list[str]:
    """Stimmt `<wurzel>/.index/brain.sqlite` mit den Dateien überein? Leer = ja oder kein Index.

    Eigenständig, ohne das Plugin: liest die Datei nur (`mode=ro`) und vergleicht Pfad,
    Änderungszeit (`mtime_ns`) und Größe jeder Node-Datei mit der Zeile im Index. Der Index ist
    abgeleitet und löschbar; eine Abweichung heißt `/index bauen`, nie Dateien ändern."""
    import sqlite3
    datei = wurzel / ".index" / "brain.sqlite"
    if not datei.is_file():
        return []
    try:
        con = sqlite3.connect(f"file:{datei.resolve().as_posix()}?mode=ro", uri=True, timeout=3)
    except sqlite3.Error as e:
        return [f"Index nicht lesbar: {e}"]
    try:
        mein = wurzel.resolve().as_posix()
        zeilen = con.execute("SELECT pfad, mtime, groesse, kein_node FROM nodes WHERE wurzel = ?",
                             (mein,)).fetchall()
        nodes = con.execute("SELECT count(*) FROM nodes WHERE kein_node = 0").fetchone()[0]
        fts = con.execute("SELECT count(*) FROM fts").fetchone()[0]
    except sqlite3.Error as e:
        return [f"Index nicht lesbar ({e}): /index bauen"]
    finally:
        con.close()
    if not zeilen:
        return [f"{wurzel}: der Index kennt diese Wurzel nicht (BRAIN_ROOT geändert?): /index bauen"]
    im_index = {z[0]: (z[1], z[2]) for z in zeilen}
    befunde: list[str] = []
    gesehen: set[str] = set()
    for p in alle_dateien(wurzel):
        if not _ist_node(wurzel, p):
            continue
        rel = p.relative_to(wurzel).as_posix()
        gesehen.add(rel)
        st = p.stat()
        if rel not in im_index:
            befunde.append(f"{rel}: fehlt im Index")
        elif im_index[rel] != (st.st_mtime_ns, st.st_size):
            befunde.append(f"{rel}: im Index veraltet (Datei geändert)")
    for rel in sorted(set(im_index) - gesehen):
        befunde.append(f"{rel}: steht im Index, die Datei gibt es nicht mehr")
    if nodes != fts:
        befunde.append(f"Index in sich widersprüchlich: {nodes} Nodes, {fts} FTS-Zeilen")
    return befunde


def faellig(wurzel: Path, heute: str) -> dict[str, list[str]]:
    """Fälliges nach Art: pruefen, abgelaufen, abgeloest, noch_nicht."""
    ergebnis: dict[str, list[str]] = {"pruefen": [], "abgelaufen": [], "abgeloest": [], "noch_nicht": []}
    for p in alle_dateien(wurzel):
        if not _ist_node(wurzel, p):
            continue
        felder, _ = lies(p)
        if not felder:
            continue
        d = {k: str(feld(felder, k)).strip() for k in ("valid_from", "review_after", "sunset",
                                                        "invalid_at", "superseded_by")}
        d["sunset"] = d["invalid_at"] or d["sunset"]
        if datum_gueltig(d["review_after"]) and d["review_after"] <= heute:
            ergebnis["pruefen"].append(f"{p.stem} — review_after {d['review_after']}")
        if datum_gueltig(d["sunset"]) and d["sunset"] <= heute:
            ergebnis["abgelaufen"].append(f"{p.stem} — invalid_at {d['sunset']}")
        if d["superseded_by"]:
            ergebnis["abgeloest"].append(f"{p.stem} — abgelöst durch {d['superseded_by']}")
        if datum_gueltig(d["valid_from"]) and d["valid_from"] > heute:
            ergebnis["noch_nicht"].append(f"{p.stem} — gilt erst ab {d['valid_from']}")
    return ergebnis


TITEL = {"pruefen": "Prüfung fällig", "abgelaufen": "Abgelaufen",
         "abgeloest": "Abgelöst", "noch_nicht": "Noch nicht gültig"}


def selftest() -> None:
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        w = Path(tmp)
        gut = ("---\nname: a\ndescription: x\ntype: claim\ntags: [t1, t2, t3, t4]\n"
               "date: 2026-01-01\n---\nVerwandt: [[b]]\n")
        (w / "a.md").write_text(gut, encoding="utf-8")
        (w / "b.md").write_text(gut.replace("name: a", "name: b").replace("[[b]]", "[[a]]"), encoding="utf-8")
        assert pruefe(w) == [], pruefe(w)

        native = ("---\nname: n\ndescription: x\nmetadata:\n  node_type: memory\n  type: claim\n"
                  "  timestamp: 2026-01-01\n  tags:\n    - t1\n    - t2\n    - t3\n    - t4\n---\n[[a]]\n")
        (w / "n.md").write_text(native, encoding="utf-8")
        assert pruefe(w) == [], pruefe(w)

        (w / "c.md").write_text("kein kopf\n", encoding="utf-8")
        (w / "d.md").write_text(gut.replace("name: a", "name: d").replace("[[b]]", "[[weg]]"), encoding="utf-8")
        (w / "e.md").write_text(gut.replace("name: a", "name: e").replace("Verwandt: [[b]]", "allein"),
                                encoding="utf-8")
        meldungen = " | ".join(pruefe(w))
        assert "kein Frontmatter" in meldungen, meldungen
        assert "toter Link [[weg]]" in meldungen, meldungen
        assert "e: Waise" in meldungen, meldungen
    print("selftest ok")


def main(argv: list[str]) -> int:
    if "--selftest" in argv:
        selftest()
        return 0
    heute = datetime.now().strftime("%Y-%m-%d")
    args = list(argv)
    if "--heute" in args:
        i = args.index("--heute")
        if i + 1 >= len(args) or not datum_gueltig(args[i + 1]):
            print("--heute braucht ein Datum (JJJJ-MM-TT)")
            return 2
        heute = args[i + 1]
        del args[i:i + 2]
    nur_faellig = "--faellig" in args
    mit_index = "--index" in args
    args = [a for a in args if a not in ("--faellig", "--index")]
    wurzel = Path(args[0] if args else os.environ.get("BRAIN_ROOT", "."))
    if not wurzel.is_dir():
        print(f"Kein Ordner: {wurzel}")
        return 2

    if nur_faellig:
        liste = faellig(wurzel, heute)
        for art, titel in TITEL.items():
            if liste[art]:
                print(f"{titel}:")
                for zeile in liste[art]:
                    print(f"  {zeile}")
        handlungsbedarf = len(liste["pruefen"]) + len(liste["abgelaufen"])
        print(f"\n{handlungsbedarf} fällig (Stichtag {heute}).")
        return 1 if handlungsbedarf else 0

    if mit_index:
        if not (wurzel / ".index" / "brain.sqlite").is_file():
            print("Kein Index vorhanden (.index/brain.sqlite): nichts zu prüfen.")
            return 0
        abweichungen = pruefe_index(wurzel)
        for zeile in abweichungen:
            print(zeile)
        print(f"\nIndex: {len(abweichungen)} Abweichung(en)." if abweichungen
              else "Index und Dateien stimmen überein.")
        return 1 if abweichungen else 0

    treffer = pruefe(wurzel)
    for zeile in treffer:
        print(zeile)
    print(f"\n{len(treffer)} Befund(e).")
    hinweise = typ_hinweise(wurzel)
    for zeile in hinweise:
        print(zeile)
    if hinweise:
        print(f"{len(hinweise)} Hinweis(e) zum Typ (zählen nicht als Befund).")
    return 1 if treffer else 0


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    raise SystemExit(main(sys.argv[1:]))

"""Minimaler Frontmatter-Leser, nur Standardbibliothek.

Liest genau die YAML-Teilmenge, die ein Brain-Node braucht:

    key: wert                     einfacher Wert, mit oder ohne Anführungszeichen
    tags: [a, b, c]               Liste in einer Zeile
    tags:                         Liste über mehrere Zeilen
      - a
      - b
    metadata:                     eine verschachtelte Ebene (natives Claude-Code-Format)
      type: claim
      tags: [a, b]

    description: >                Mehrzeiliger Wert (`>` gefaltet, `|` zeilenweise, mit `-`/`+`)
      erste Zeile
      zweite Zeile

Alles andere (Anker, verschachtelte Listen von Mappings) wird nicht verstanden und
bewusst überlesen. Werte bleiben Zeichenketten bzw. Listen von
Zeichenketten; ein Datum ist hier einfach `2026-01-01`.
"""
from __future__ import annotations

import re
from datetime import datetime
from typing import Any

# Das unsichtbare Zeichen vor "?---" ist ein BOM: Dateien aus manchen Windows-Editoren
# beginnen damit, und ohne die Toleranz gälte so eine Datei fälschlich als "kein
# Frontmatter".
_FM = re.compile(r"\A﻿?---[ \t]*\r?\n(.*?)\r?\n---[ \t]*(?:\r?\n|\Z)(.*)", re.S)


def _unquote(wert: str) -> str:
    wert = wert.strip()
    if len(wert) >= 2 and wert[0] == wert[-1] and wert[0] in "\"'":
        innen = wert[1:-1]
        if wert[0] == '"':
            innen = innen.replace('\\"', '"').replace("\\\\", "\\")
        else:
            innen = innen.replace("''", "'")
        return innen
    # Kommentar am Zeilenende nur bei unquotierten Werten abschneiden.
    return re.split(r"\s+#", wert, maxsplit=1)[0].strip()


def _skalar(wert: str) -> Any:
    wert = wert.strip()
    if wert.startswith("[") and wert.endswith("]"):
        innen = wert[1:-1].strip()
        if not innen:
            return []
        return [_unquote(t) for t in innen.split(",") if t.strip()]
    return _unquote(wert)


def _einzug(zeile: str) -> int:
    return len(zeile) - len(zeile.lstrip(" \t"))


def _mapping(zeilen: list[str], i: int, einzug: int) -> tuple[dict[str, Any], int]:
    ergebnis: dict[str, Any] = {}
    while i < len(zeilen):
        zeile = zeilen[i]
        if not zeile.strip() or zeile.lstrip().startswith("#"):
            i += 1
            continue
        ind = _einzug(zeile)
        if ind < einzug:
            break
        if ind > einzug or zeile.lstrip().startswith("- "):
            i += 1  # fremde Struktur, überlesen
            continue
        schluessel, doppelpunkt, rest = zeile.strip().partition(":")
        if not doppelpunkt:
            i += 1
            continue
        schluessel = schluessel.strip().strip("\"'")
        rest = rest.strip()
        i += 1
        if re.fullmatch(r"[>|][+\-]?\d?", rest):
            zeilen_wert = []
            while i < len(zeilen) and (not zeilen[i].strip() or _einzug(zeilen[i]) > einzug):
                zeilen_wert.append(zeilen[i].strip())
                i += 1
            if rest[0] == ">":
                ergebnis[schluessel] = " ".join(z for z in zeilen_wert if z).strip()
            else:
                ergebnis[schluessel] = "\n".join(zeilen_wert).strip()
            continue
        if rest:
            ergebnis[schluessel] = _skalar(rest)
            continue
        # Leerer Wert: Liste oder verschachteltes Mapping folgt (oder wirklich leer).
        j = i
        while j < len(zeilen) and (not zeilen[j].strip() or zeilen[j].lstrip().startswith("#")):
            j += 1
        if j >= len(zeilen) or _einzug(zeilen[j]) <= einzug and not zeilen[j].lstrip().startswith("- "):
            ergebnis[schluessel] = ""
            continue
        if zeilen[j].lstrip().startswith("- "):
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
            ergebnis[schluessel] = eintraege
            i = j
        else:
            ergebnis[schluessel], i = _mapping(zeilen, j, _einzug(zeilen[j]))
    return ergebnis, i


def parse(text: str) -> tuple[dict[str, Any] | None, str]:
    """(Felder, Body). Ohne Frontmatter: (None, text)."""
    treffer = _FM.match(text)
    if not treffer:
        return None, text
    felder, _ = _mapping(treffer.group(1).splitlines(), 0, 0)
    return felder, treffer.group(2)


def feld(felder: dict[str, Any], *namen: str) -> Any:
    """Erster nicht leerer Wert unter den Namen: oben, sonst unter `metadata:`.

    Das native Claude-Code-Format legt alles außer `name` und `description` unter
    `metadata:` ab und nennt das Datum `timestamp`. Die flache Konvention dieses Kits
    kennt `date`. Wer beide Formen lesen will, fragt mit mehreren Namen.
    """
    meta = felder.get("metadata") if isinstance(felder.get("metadata"), dict) else {}
    for name in namen:
        for quelle in (felder, meta):
            wert = quelle.get(name)
            if wert not in (None, "", []):
                return wert
    return ""


def als_liste(wert: Any) -> list[str]:
    if isinstance(wert, list):
        return [str(w) for w in wert if str(w).strip()]
    if isinstance(wert, str) and wert.strip():
        return [wert.strip()]
    return []


_ISO = re.compile(r"^\d{4}-\d{2}-\d{2}")


def iso_datum(wert: Any) -> str:
    """`2026-01-01` aus einem Wert, sonst leer."""
    m = _ISO.match(str(wert or "").strip())
    if not m:
        return ""
    try:
        datetime.strptime(m.group(0), "%Y-%m-%d")
    except ValueError:
        return ""
    return m.group(0)


def pruefung_gilt(geprueft_von: str, geprueft_am: str, geaendert: str) -> tuple[bool, str]:
    """(gilt, Grund). Eine menschliche Prüfung zählt nur, wenn `reviewed_at` ein Datum ist
    und nicht VOR der letzten inhaltlichen Änderung liegt (`modified`, sonst `date`).
    Wer den Inhalt nach der Prüfung ändert, hat eine ungeprüfte Aussage."""
    if not str(geprueft_von or "").strip():
        return False, "keine Prüfung eingetragen (reviewed_by fehlt)"
    am = iso_datum(geprueft_am)
    if not am:
        return False, "reviewed_at fehlt oder ist kein Datum (JJJJ-MM-TT)"
    stand = iso_datum(geaendert)
    if stand and am < stand:
        return False, f"reviewed_at {am} liegt vor der letzten Änderung {stand}: erneut prüfen"
    return True, ""

"""PostToolUse (Write|Edit): tote Verweise in einer geschriebenen Brain-Datei melden.

Geprüft werden nur Dateien unterhalb von `$BRAIN_ROOT` (ohne Punktordner wie `.daily`):

  1. `[[wikilinks]]` zeigen auf eine Markdown-Datei in einer der Wurzeln. Einbettungen
     (`![[bild.png]]`), reine Anker (`[[#Abschnitt]]`) und Anlagen zählen nicht.
  2. Relative Markdown-Links `[text](pfad.md)` zeigen auf eine vorhandene Datei.

Code (Blöcke und Inline) wird vorher entfernt, damit Beispiele wie `[[beispiel]]` in einer
Erklärung nicht als kaputt gelten. Der Hook meldet nur, er blockiert nie: Ein fehlendes
Ziel ist ein Hinweis, kein Tor. Ohne `BRAIN_ROOT` tut er nichts, denn ein leerer
Node-Index würde jeden Link als kaputt melden.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from urllib.parse import unquote

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "lib"))

_BLOCK = re.compile(r"```.*?```", re.S)
_INLINE = re.compile(r"`[^`\n]*`")
# `(?<!!)`: eine Einbettung `![[bild.png]]` ist kein Verweis auf einen Node.
_WIKI = re.compile(r"(?<!!)\[\[\s*([^\]|]+?)\s*(?:\|[^\]]*)?\]\]")
_MDLINK = re.compile(r"(?<!!)\[[^\]]+\]\(([^)\s]+?\.md)(?:#[^)]*)?\)")
# Ziele mit einer Dateiendung, die kein Node ist ([[bild.png]], [[handbuch.pdf]]).
_FREMDE_ENDUNG = re.compile(r"\.(?:png|jpe?g|gif|svg|webp|pdf|mp[34]|mov|zip|csv|xlsx?|docx?|pptx?|txt)$", re.I)


def finde_tote_links(text: str, datei: Path, ids: set[str]) -> list[str]:
    from brain_graph import norm
    text = _INLINE.sub("", _BLOCK.sub("", text))
    tot = []
    for ziel in _WIKI.findall(text):
        name = ziel.split("#")[0].strip()
        if not name or _FREMDE_ENDUNG.search(name):
            continue  # reiner Anker ([[#Abschnitt]]) oder Anlage, kein Node
        if norm(name) not in ids:
            tot.append(f"[[{ziel}]] — kein Node dieses Namens")
    for link in _MDLINK.findall(text):
        if link.startswith(("http://", "https://", "mailto:")):
            continue
        if not (datei.parent / unquote(link)).resolve().exists():
            tot.append(f"{link} — Datei nicht gefunden (relativ zu {datei.name})")
    return tot


def main() -> None:
    import kitconfig
    from brain_graph import norm

    if kitconfig.ist_kindprozess():
        return
    root = kitconfig.brain_root()
    if root is None:
        return
    eingabe = kitconfig.lies_hook_eingabe()
    werkzeug = eingabe.get("tool_input") or {}
    pfad = werkzeug.get("file_path") or werkzeug.get("path")
    if not pfad:
        return
    datei = Path(pfad)
    if datei.suffix.lower() not in {".md", ".markdown"} or not datei.is_file():
        return
    try:
        rel = datei.resolve().relative_to(root)
    except ValueError:
        return  # außerhalb des Brains
    if any(t.startswith(".") for t in rel.parts) or rel.parts[0] == "_vorschlaege":
        return
    # Gültige Ziele sind ALLE Markdown-Dateien der Wurzeln, auch MEMORY.md, INDEX.md und
    # `_`-Dateien (decisions/_queue.md): Auf sie wird zu Recht verlinkt.
    ids: set[str] = set()
    for wurzel in kitconfig.alle_wurzeln():
        for p in wurzel.rglob("*.md"):
            if not any(t.startswith(".") for t in p.relative_to(wurzel).parts):
                ids.add(norm(p.stem))
    tot = finde_tote_links(datei.read_text(encoding="utf-8", errors="replace"), datei, ids)
    if not tot:
        return
    meldung = ("LINK-PRÜFUNG: Die eben geschriebene Datei verweist auf Ziele, die es nicht "
               "gibt. Korrigiere das Ziel oder lege den fehlenden Node an:\n- "
               + "\n- ".join(tot[:20]))
    print(json.dumps({"hookSpecificOutput": {
        "hookEventName": "PostToolUse", "additionalContext": meldung}}))


if __name__ == "__main__":
    try:
        main()
    except BaseException:
        pass
    sys.exit(0)

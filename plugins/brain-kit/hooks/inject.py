"""UserPromptSubmit: das passende Wissen vor jedem Prompt einspielen.

Sucht lexikalisch im Graphen (Titel/Slug/Tags dreifach, Beschreibung einfach, seltene
Begriffe schwerer), geht eine Kante weiter und gibt eine kompakte Liste als
`additionalContext` zurück — Einzeiler der besten fünf Nodes, nie ganze Texte.

Ohne Modellaufruf. Gesucht wird in den Dateien oder, wenn es einen frischen gibt, im
SQLite-Index (`lib/index.py`, `/index`); der Index ist nur eine Beschleunigung, jeder Fehler
dort fällt auf die Dateisuche zurück. Jeder Fehler und ein fehlendes `BRAIN_ROOT` enden
still mit Exit 0: Ein Gedächtnis-Helfer darf keinen Turn kosten.

Protokoll: `$BRAIN_ROOT/.inject-log/<datum>.jsonl`, eine Zeile je Prompt mit Treffern
und den Suchbegriffen, die einen Node getroffen haben (nie der Prompt, nie seine übrigen
Wörter), dazu `load_ms` und `search_ms`. Ohne dieses Protokoll ist die Trefferqualität
unbeobachtbar, denn der Block erscheint nie im Terminal.

Nur gültige Nodes werden eingespielt; Abgelaufenes, Abgelöstes und Künftiges bleibt im
Graphen, kommt aber nicht in den Kontext (ein abgelöster Node wird durch seinen
Nachfolger ersetzt).
"""
from __future__ import annotations

import json
import sys
import time
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "lib"))

MAX_TREFFER = 5
MIN_PROMPT = 8
LOGORDNER = ".inject-log"
# Das Lesen aller Dateien darf nicht in das Zeitlimit des Hooks (8 s) laufen: Ein Abbruch
# dort hinterließe weder Treffer noch Protokollzeile, und es sähe aus wie "kein Treffer".
LADE_FRIST_S = 5.0


def _protokoll(root: Path, graph, begriffe: set[str], treffer: list, load_ms: int, search_ms: int,
               suche: dict | None = None) -> None:
    """Eine Zeile je Prompt. Der Prompt selbst und seine Wörter, die in keinem Node stehen,
    kommen nicht vor: Protokolliert werden nur Begriffe, die einen Node getroffen haben
    (sie stehen ohnehin im Vault), dazu die Zahl der übrigen."""
    try:
        ordner = root / LOGORDNER
        ordner.mkdir(parents=True, exist_ok=True)
        gefunden = sorted(begriffe & graph.gefundene_begriffe)
        zeile = {
            "ts": datetime.now().astimezone().isoformat(timespec="seconds"),
            "terms": gefunden[:40],
            "terms_ohne_treffer": len(begriffe) - len(gefunden),
            "hits": [{"rang": i, "slug": n.slug, "typ": n.node_type, "eigene": n.eigene}
                     for i, n in enumerate(treffer, 1)],
            "nodes": graph.count(),
            "load_ms": load_ms,
            "search_ms": search_ms,
            "ms": load_ms + search_ms,
        }
        if graph.unvollstaendig:
            zeile["unvollstaendig"] = True
        if suche:
            zeile["suche"] = suche.get("suche", "dateien")
            if suche.get("rueckfall"):
                zeile["rueckfall"] = suche["rueckfall"]
        with (ordner / f"{datetime.now():%Y-%m-%d}.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps(zeile, ensure_ascii=False) + "\n")
    except Exception:
        pass


def waehle_treffer(graph, prompt: str, heute: str | None = None) -> tuple[list, dict]:
    """Die besten gültigen Nodes. Was nicht mehr gilt, wird nicht eingespielt; ein abgelöster
    Node wird durch seinen gültigen Nachfolger ersetzt. Gelöscht wird nichts: die Nodes
    bleiben im Graphen und per Suche ohne `nur_gueltig` auffindbar."""
    roh = graph.search(prompt, limit=MAX_TREFFER * 2, heute=heute)
    treffer: list = []
    ersetzt: dict[int, str] = {}
    gesehen: set[int] = set()
    for n in roh:
        if n.gueltig(heute):
            kandidat = n
        else:
            kandidat = graph.get(n.superseded_by) if n.superseded_by else None
            if kandidat is None or not kandidat.gueltig(heute):
                continue
            ersetzt[id(kandidat)] = n.slug
        if id(kandidat) in gesehen:
            continue
        gesehen.add(id(kandidat))
        treffer.append(kandidat)
        if len(treffer) >= MAX_TREFFER:
            break
    return treffer, ersetzt


def baue_block(graph, prompt: str, heute: str | None = None) -> tuple[str, list]:
    """(Kontextblock, Treffer). Leerer Block, wenn nichts passt."""
    treffer, ersetzt = waehle_treffer(graph, prompt, heute)
    if not treffer:
        return "", []
    zeilen = [
        "## Brain-Kontext (automatisch aus dem Wissensgraphen)",
        "Passend zu dieser Anfrage. Vertiefe per Datei lesen und verlinke neue "
        "Erkenntnisse an diese Nodes:",
    ]
    gesehen = {n.slug for n in treffer}
    for n in treffer:
        zeile = f"- {n.line(heute)}"
        if id(n) in ersetzt:
            zeile += f" (löst {ersetzt[id(n)]} ab)"
        zeilen.append(zeile)
        nachbarn = [m for m in graph.neighbors(n, limit=8)
                    if m.slug not in gesehen and m.gueltig(heute)]
        if nachbarn:
            zeilen.append("  ↳ verknüpft: " + " · ".join(
                f"[{m.node_type}] {m.slug}" + ("" if m.eigene else f" [Team: {m.wurzelname()}]")
                for m in nachbarn[:3]))
    return "\n".join(zeilen), treffer


def main() -> None:
    import kitconfig
    if kitconfig.ist_kindprozess() or not kitconfig.einspielen_an():
        return
    root = kitconfig.brain_root()
    if root is None:
        return
    eingabe = kitconfig.lies_hook_eingabe()
    prompt = str(eingabe.get("prompt") or "").strip()
    if len(prompt) < MIN_PROMPT:
        return

    from index import lade_graph
    # Der Zeitnehmer läuft vor dem Lesen der Dateien: Das ist der größere Teil der Wartezeit.
    # `lade_graph` nimmt den Index, wenn es einen frischen gibt, sonst die Dateisuche; ein Rückfall
    # steht im Protokoll und in flush.log.
    t0 = time.perf_counter()
    graph, suche = lade_graph(kitconfig.alle_wurzeln(), frist_s=LADE_FRIST_S)
    t1 = time.perf_counter()
    if suche.get("rueckfall") and not suche["rueckfall"].startswith("BRAIN_KIT_INDEX"):
        kitconfig.logge(root, "index", f"Rückfall auf die Dateisuche: {suche['rueckfall']}")
    if not graph.ok():
        return
    try:
        block, treffer = baue_block(graph, prompt)
    except Exception as e:  # Indexfehler während der Suche: nicht still schlucken, sondern Dateisuche
        if suche.get("suche") != "index":
            raise
        kitconfig.logge(root, "index", f"Rückfall auf die Dateisuche während der Suche: {type(e).__name__}: {str(e)[:200]}")
        try:
            graph.close()
        except Exception:
            pass
        from brain_graph import BrainGraph
        graph = BrainGraph(kitconfig.alle_wurzeln(), frist_s=LADE_FRIST_S)
        suche = {"suche": "dateien", "rueckfall": f"Suche im Index: {type(e).__name__}"}
        if not graph.ok():
            return
        block, treffer = baue_block(graph, prompt)
    t2 = time.perf_counter()
    _protokoll(root, graph, graph.terms(prompt), treffer,
               int((t1 - t0) * 1000), int((t2 - t1) * 1000), suche)
    if block:
        print(json.dumps({"hookSpecificOutput": {
            "hookEventName": "UserPromptSubmit",
            "additionalContext": block,
        }}))  # ASCII-escaped: unabhängig von der Konsolencodepage


if __name__ == "__main__":
    try:
        main()
    except BaseException:  # auch SystemExit/KeyboardInterrupt: nie einen Turn kosten
        pass
    sys.exit(0)

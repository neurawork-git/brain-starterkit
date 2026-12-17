"""Misst die Trefferqualität des Einspiel-Hooks gegen ein Goldset. Ohne Modellaufruf.

    python scripts/inject_bench.py
    python scripts/inject_bench.py --root <vault> [--root <team-vault> ...] --goldset <datei.md> [--verbose]
    python scripts/inject_bench.py --gate        # Exit 1, wenn die Suche die Basislinie nicht schlägt

Das Goldset ist eine Markdown-Tabelle `| Prompt | `slug` |` (siehe
beispiele/goldset-vorlage.md). Je Prompt läuft dieselbe Suche, die der Hook benutzt
(`plugins/brain-kit/lib/brain_graph.py`): nicht eine Nachbildung, sonst misst man den
Nachbau. Ausgegeben werden Recall@5 und MRR (über die besten zehn).

Basislinie: Dieselben Prompts, gesucht mit einem dummen grep, der nur zählt, wie oft die Wörter des
Prompts (ab drei Zeichen, ohne Stoppwortliste, ohne Faltung, kleingeschrieben) als ganzes Wort
im Rohtext eines Nodes stehen.
Eine Änderung an der Suche ist nur dann eine Verbesserung, wenn sie diese Basislinie schlägt;
`--gate` prüft genau das (MRR größer, Recall@5 nicht kleiner).

Negativzeilen: Steht in der zweiten Spalte `nichts`, soll der Hook zu diesem Prompt nichts
einspielen (Gesprächsfloskeln wie "ja mach weiter"). Sie werden getrennt gezählt.

`--root` darf mehrfach stehen (eigener Vault zuerst, dann Team-Bestände), wie `BRAIN_ROOT`
und `BRAIN_ROOTS` im Hook. Ein erwarteter Slug, den es im Vault nicht gibt, wird getrennt
ausgewiesen und beendet den Lauf mit Exit 1, statt als Suchfehler zu zählen.

Drei Wege nebeneinander, mit denselben Prompts:
  Basislinie  der dumme grep (siehe oben)
  Suche       die Dateisuche des Hooks (`BrainGraph`)
  Index       dieselbe Rangfolge über den SQLite-Index (`lib/index.py`), für die Messung in einem
              Temp-Ordner gebaut; die Wurzeln bleiben unberührt. Ohne FTS5 entfällt die Zeile.
`--gate` verlangt zusätzlich, dass der Index die Basislinie nicht unterschreitet (MRR und Recall@5
nicht kleiner).

Standard: Beispiel-Vault `vault/` und `beispiele/goldset-vorlage.md`. Ohne `--gate` ist Exit 0
ein zustande gekommener Lauf; die Zahlen sind eine Messung, kein Gate.
"""
from __future__ import annotations

import argparse
import re
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "plugins" / "brain-kit" / "lib"))
sys.path.insert(0, str(REPO / "plugins" / "brain-kit" / "hooks"))

from brain_graph import BrainGraph, falte, norm  # noqa: E402
from index import BrainIndex, IndexFehler, IndexGraph, fts5_verfuegbar  # noqa: E402,F401

ZEILE = re.compile(r"^\|\s*(?P<prompt>[^|]+?)\s*\|\s*(?P<node>[^|]+?)\s*\|\s*$")
SLUG = re.compile(r"`([^`]+)`")
TOP_K, TOP_MRR = 5, 10


def lies_goldset(datei: Path) -> list[tuple[str, list[str]]]:
    """Zeilen (Prompt, [erwartete Slugs]). Eine Negativzeile hat die Liste []. Kopf,
    Trennzeile und Fließtext entfallen."""
    zeilen = []
    for roh in datei.read_text(encoding="utf-8-sig").splitlines():
        m = ZEILE.match(roh.strip())
        if not m:
            continue
        if set(m.group("prompt")) <= set("-: "):
            continue
        slugs = SLUG.findall(m.group("node"))
        if not slugs:
            if m.group("node").strip(" *_()`").lower() == "nichts":
                zeilen.append((m.group("prompt"), []))
            continue
        zeilen.append((m.group("prompt"), [s.strip() for s in slugs]))
    return zeilen


def _kennzahlen(raenge: list[int]) -> tuple[float, float]:
    n = max(len(raenge), 1)
    return (sum(1 for r in raenge if 0 < r <= TOP_K) / n,
            sum(1.0 / r for r in raenge if r) / n)


def messe(graph: BrainGraph, goldset: list[tuple[str, list[str]]]) -> dict:
    """Misst die Suche des Hooks. Negativzeilen und unbekannte Ziele laufen getrennt."""
    from inject import MIN_PROMPT, waehle_treffer
    raenge, details, unbekannt = [], [], []
    negativ_n = negativ_ok = 0
    for prompt, erwartet in goldset:
        if not erwartet:
            negativ_n += 1
            eingespielt = ([] if len(prompt.strip()) < MIN_PROMPT
                           else waehle_treffer(graph, prompt)[0])
            negativ_ok += not eingespielt
            if eingespielt:
                details.append((prompt, ["(nichts)"], -1))
            continue
        fehlen = [e for e in erwartet if graph.get(e) is None]
        if fehlen:
            unbekannt.extend(fehlen)
            continue
        ziel = {norm(e) for e in erwartet}
        ergebnis = [norm(n.slug) for n in graph.search(prompt, limit=TOP_MRR, nur_gueltig=True)]
        rang = next((i for i, s in enumerate(ergebnis, 1) if s in ziel), 0)
        raenge.append(rang)
        details.append((prompt, erwartet, rang))
    recall, mrr = _kennzahlen(raenge)
    return {"n": len(raenge), "recall_at_5": recall, "mrr": mrr, "details": details,
            "negativ_n": negativ_n, "negativ_ok": negativ_ok, "unbekannt": unbekannt}


def basislinie(graph: BrainGraph, goldset: list[tuple[str, list[str]]]) -> dict:
    """Dieselben Prompts mit reinem Wortzählen: die Latte, die jede Suche reißen muss."""
    texte = {}
    for n in graph.nodes():
        try:
            texte[id(n)] = (n, n.path.read_text(encoding="utf-8", errors="replace").lower())
        except OSError:
            continue
    raenge = []
    for prompt, erwartet in goldset:
        if not erwartet or any(graph.get(e) is None for e in erwartet):
            continue
        woerter = set(re.findall(r"\w{3,}", prompt.lower()))  # kein Stoppwort, keine Faltung
        bewertet = []
        for n, text in texte.values():
            punkte = sum(len(re.findall(rf"(?<!\w){re.escape(w)}(?!\w)", text)) for w in woerter)
            if punkte:
                bewertet.append((-punkte, n.slug, n))
        bewertet.sort(key=lambda x: (x[0], x[1]))
        ergebnis = [norm(n.slug) for _, _, n in bewertet[:TOP_MRR]]
        ziel = {norm(e) for e in erwartet}
        raenge.append(next((i for i, s in enumerate(ergebnis, 1) if s in ziel), 0))
    recall, mrr = _kennzahlen(raenge)
    return {"n": len(raenge), "recall_at_5": recall, "mrr": mrr}


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--root", action="append", help="Vault; mehrfach für Team-Bestände")
    ap.add_argument("--goldset", default=str(REPO / "beispiele" / "goldset-vorlage.md"))
    ap.add_argument("--verbose", "-v", action="store_true", help="auch Treffer je Zeile zeigen")
    ap.add_argument("--gate", action="store_true", help="Exit 1, wenn die Basislinie nicht geschlagen wird")
    args = ap.parse_args(argv)

    wurzeln = [Path(r) for r in (args.root or [str(REPO / "vault")])]
    goldset_datei = Path(args.goldset)
    for root in wurzeln:
        if not root.is_dir():
            print(f"Kein Ordner: {root}")
            return 2
    if not goldset_datei.is_file():
        print(f"Goldset nicht gefunden: {goldset_datei}")
        return 2
    goldset = lies_goldset(goldset_datei)
    if not goldset:
        print(f"Keine Zeilen im Goldset: {goldset_datei}")
        return 2
    graph = BrainGraph(wurzeln)
    if not graph.ok():
        print(f"Keine Nodes mit Frontmatter unter {', '.join(map(str, wurzeln))}")
        return 2

    erg = messe(graph, goldset)
    basis = basislinie(graph, goldset)
    idx_erg = None
    if fts5_verfuegbar():
        with tempfile.TemporaryDirectory(prefix="brain-bench-") as tmp:
            try:
                idx = BrainIndex(wurzeln, Path(tmp))
                idx.aktualisiere()
                ig = IndexGraph(idx, idx.verbinde())
                try:
                    idx_erg = messe(ig, goldset)
                finally:
                    ig.close()
            except IndexFehler as e:
                print(f"Index nicht messbar: {e}")
    for prompt, erwartet, rang in erg["details"]:
        if args.verbose or not 0 < rang <= TOP_K:
            status = ("eingespielt, soll nichts" if rang == -1 else
                      f"Rang {rang}" if rang else f"nicht unter den besten {TOP_MRR}")
            print(f"  {status:<28} {prompt[:70]}  -> {', '.join(erwartet)}")
    if erg["unbekannt"]:
        print("Erwartete Slugs ohne Node (Goldset oder Vault ändern): " + ", ".join(sorted(set(erg["unbekannt"]))))
    print(f"Nodes: {graph.count()}  Prompts: {erg['n']}")
    print(f"Suche      Recall@{TOP_K}: {erg['recall_at_5']:.3f}   MRR: {erg['mrr']:.3f}   (Dateisuche des Hooks)")
    if idx_erg is not None:
        print(f"Index      Recall@{TOP_K}: {idx_erg['recall_at_5']:.3f}   MRR: {idx_erg['mrr']:.3f}   (SQLite-FTS5, gleiche Rangfolge)")
    else:
        print("Index      nicht gemessen (kein FTS5 in dieser SQLite-Fassung)")
    print(f"Basislinie Recall@{TOP_K}: {basis['recall_at_5']:.3f}   MRR: {basis['mrr']:.3f}   (nur grep, Wortvorkommen)")
    if erg["negativ_n"]:
        print(f"Negativzeilen: {erg['negativ_ok']} von {erg['negativ_n']} blieben still")
    if erg["unbekannt"]:
        return 1
    if args.gate:
        schlaegt = erg["mrr"] > basis["mrr"] and erg["recall_at_5"] >= basis["recall_at_5"]
        if erg["negativ_ok"] < erg["negativ_n"]:
            schlaegt = False
        print("Gate: " + ("Basislinie geschlagen" if schlaegt else "NICHT bestanden"))
        index_ok = (idx_erg is None or (idx_erg["mrr"] >= basis["mrr"]
                                        and idx_erg["recall_at_5"] >= basis["recall_at_5"]))
        if idx_erg is not None:
            print("Gate Index: " + ("Basislinie nicht unterschritten" if index_ok else "UNTER der Basislinie"))
        return 0 if schlaegt and index_ok else 1
    return 0


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    raise SystemExit(main(sys.argv[1:]))

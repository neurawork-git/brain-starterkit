"""Misst Laden und Suchen mit und ohne SQLite-Index an einem erzeugten Testvault.

    python scripts/index_bench.py                       # 2000 und 10000 Nodes
    python scripts/index_bench.py --nodes 500 --nodes 5000 --anfragen 30
    python scripts/index_bench.py --json                # maschinenlesbar

Der Vault entsteht im Systemtemp (nie im Repo, nie in deinem Brain) und wird danach gelöscht
(`--behalten` lässt ihn stehen). Er ist deterministisch (`--seed`): erfundene Wörter, je Node
vier bis acht Tags, eine Beschreibung, rund 200 Wörter Text, drei Wikilinks.

Gemessen wird je Größe, in Millisekunden (Median über die Anfragen, warmer Dateicache):
  Dateisuche   Laden aller Dateien (`BrainGraph`; erst frisch geschrieben, dann im Cache), dann
               eine Suche
  Index        einmaliges Bauen, Abgleich bei unveränderten Dateien (Scan), Öffnen, eine Suche
  Hook         Wanduhrzeit eines `inject.py`-Aufrufs als Prozess, ohne und mit Index

Die Zahlen hängen an Dateisystem, Virenscanner und Rechner; sie sind eine Messung auf einer
Maschine, keine Zusage.
"""
from __future__ import annotations

import argparse
import json
import os
import random
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
PLUGIN = REPO / "plugins" / "brain-kit"
sys.path.insert(0, str(PLUGIN / "lib"))

from brain_graph import BrainGraph  # noqa: E402
from index import BrainIndex, IndexGraph, fts5_verfuegbar  # noqa: E402

SILBEN = ["ka", "ni", "fer", "rol", "tu", "ba", "len", "dor", "mi", "sa", "ve", "lo", "gra", "pe", "zun",
          "har", "bi", "ste", "wor", "el", "an", "ku", "pro", "dat", "sy", "net", "log", "cor", "ex", "ti"]
TYPEN = ["claim", "claim", "claim", "source", "entity", "feedback", "reference", "project"]
ORDNER = {"claim": "claims", "source": "sources", "entity": "entities", "feedback": "feedback",
          "reference": "references", "project": "projects"}


def erzeuge_vault(wurzel: Path, n: int, seed: int) -> list[list[str]]:
    """Schreibt n Nodes; Rückgabe: je Node die Wörter, aus denen sich eine Anfrage bauen lässt."""
    rng = random.Random(seed)
    vokabular = sorted({"".join(rng.choice(SILBEN) for _ in range(rng.randint(2, 4))) for _ in range(6000)})
    haeufig = vokabular[:150]  # Füllwörter des Textes: kommen in vielen Nodes vor
    wortlisten = []
    for i in range(n):
        typ = rng.choice(TYPEN)
        tags = rng.sample(vokabular, rng.randint(4, 8))
        beschr = rng.sample(vokabular, 12) + rng.sample(haeufig, 6)
        text = [rng.choice(haeufig) if rng.random() < 0.5 else rng.choice(vokabular) for _ in range(200)]
        ziele = [f"knoten-{rng.randrange(n):05d}" for _ in range(3)]
        slug = f"knoten-{i:05d}"
        ordner = wurzel / ORDNER[typ]
        ordner.mkdir(parents=True, exist_ok=True)
        (ordner / f"{slug}.md").write_text(
            f"---\nname: {slug}\ndescription: \"{' '.join(beschr)}\"\ntype: {typ}\n"
            f"tags: [{', '.join(tags)}]\ndate: 2026-{rng.randint(1, 12):02d}-{rng.randint(1, 28):02d}\n---\n\n"
            f"{' '.join(text)}\n\nVerwandt: {' '.join(f'[[{z}]]' for z in ziele)}\n", encoding="utf-8")
        wortlisten.append(tags[:2] + beschr[:2])
    (wurzel / "MEMORY.md").write_text("# Index\n", encoding="utf-8")
    return wortlisten


def median_ms(werte: list[float]) -> float:
    return round(statistics.median(werte) * 1000, 1)


def messe(n: int, anfragen: int, seed: int, hook_laeufe: int, behalten: bool) -> dict:
    tmp = Path(tempfile.mkdtemp(prefix=f"brain-skala-{n}-"))
    try:
        t = time.perf_counter()
        woerter = erzeuge_vault(tmp, n, seed)
        erzeugt_s = time.perf_counter() - t
        rng = random.Random(seed + 1)
        fragen = [" ".join(rng.choice(woerter)) + " " + rng.choice(woerter)[0] for _ in range(anfragen)]
        out: dict = {"nodes": n, "erzeugt_s": round(erzeugt_s, 1)}

        # Der erste Durchlauf liest frisch geschriebene Dateien (Virenscanner, kalter Cache), der
        # zweite sieht sie im Cache: beides steht in der Tabelle, der Hook erlebt meist den zweiten.
        t = time.perf_counter()
        BrainGraph([tmp])
        out["datei_laden_kalt_ms"] = round((time.perf_counter() - t) * 1000, 1)
        t = time.perf_counter()
        graph = BrainGraph([tmp])
        out["datei_laden_ms"] = round((time.perf_counter() - t) * 1000, 1)
        zeiten = []
        for f in fragen:
            t = time.perf_counter()
            graph.search(f, limit=10)
            zeiten.append(time.perf_counter() - t)
        out["datei_suche_ms"] = median_ms(zeiten)
        erwartet = [[x.slug for x in graph.search(f, limit=5)] for f in fragen]

        if fts5_verfuegbar():
            idx = BrainIndex([tmp])
            t = time.perf_counter()
            erg = idx.aktualisiere()
            out["index_bauen_s"] = round(time.perf_counter() - t, 1)
            out["index_mb"] = round(sum(p.stat().st_size for p in idx.datei.parent.glob("brain.sqlite*")) / 1e6, 1)
            t = time.perf_counter()
            idx.aktualisiere()
            out["index_abgleich_ms"] = round((time.perf_counter() - t) * 1000, 1)
            t = time.perf_counter()
            ig = IndexGraph(idx, idx.verbinde())
            out["index_oeffnen_ms"] = round((time.perf_counter() - t) * 1000, 1)
            zeiten, gleich = [], 0
            for f, soll in zip(fragen, erwartet):
                t = time.perf_counter()
                ig.search(f, limit=10)
                zeiten.append(time.perf_counter() - t)
                gleich += [x.slug for x in ig.search(f, limit=5)] == soll
            out["index_suche_ms"] = median_ms(zeiten)
            out["gleiche_top5"] = f"{gleich}/{len(fragen)}"
            ig.close()
            assert erg["vollstaendig"]

        env = {k: v for k, v in os.environ.items() if not k.startswith("BRAIN_")}
        env["BRAIN_ROOT"] = str(tmp)
        eingabe = json.dumps({"prompt": "Wie hängt " + fragen[0] + " zusammen"}).encode("utf-8")

        def hook(extra: dict) -> float:
            zeiten = []
            for _ in range(hook_laeufe):
                t = time.perf_counter()
                subprocess.run([sys.executable, str(PLUGIN / "hooks" / "inject.py")], input=eingabe,
                               capture_output=True, env={**env, **extra}, timeout=120)
                zeiten.append(time.perf_counter() - t)
            return median_ms(zeiten)

        out["hook_ohne_index_ms"] = hook({"BRAIN_KIT_INDEX": "aus"})
        if fts5_verfuegbar():
            out["hook_mit_index_ms"] = hook({})
        if behalten:
            out["ordner"] = str(tmp)
        return out
    finally:
        if not behalten:
            shutil.rmtree(tmp, ignore_errors=True)


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--nodes", type=int, action="append", help="Größe des Testvaults (mehrfach möglich)")
    ap.add_argument("--anfragen", type=int, default=20)
    ap.add_argument("--hook-laeufe", type=int, default=5)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--behalten", action="store_true")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    ergebnisse = [messe(n, a.anfragen, a.seed, a.hook_laeufe, a.behalten) for n in (a.nodes or [2000, 10000])]
    if a.json:
        print(json.dumps(ergebnisse, indent=2))
        return 0
    zeilen = [
        ("Nodes", "nodes"), ("Dateisuche: Laden, frisch geschrieben (ms)", "datei_laden_kalt_ms"), ("Dateisuche: Laden, im Cache (ms)", "datei_laden_ms"), ("Dateisuche: Suche (ms)", "datei_suche_ms"),
        ("Index: Bauen einmalig (s)", "index_bauen_s"), ("Index: Größe (MB)", "index_mb"),
        ("Index: Abgleich ohne Änderung (ms)", "index_abgleich_ms"), ("Index: Öffnen (ms)", "index_oeffnen_ms"),
        ("Index: Suche (ms)", "index_suche_ms"), ("gleiche Top 5 wie Dateisuche", "gleiche_top5"),
        ("Hook ohne Index, gesamt (ms)", "hook_ohne_index_ms"), ("Hook mit Index, gesamt (ms)", "hook_mit_index_ms"),
    ]
    print("| Messwert | " + " | ".join(str(e["nodes"]) for e in ergebnisse) + " |")
    print("|---|" + "---|" * len(ergebnisse))
    for titel, key in zeilen[1:]:
        print(f"| {titel} | " + " | ".join(str(e.get(key, "–")) for e in ergebnisse) + " |")
    return 0


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    raise SystemExit(main(sys.argv[1:]))

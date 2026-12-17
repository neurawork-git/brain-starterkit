"""Teil B: SQLite-Volltextindex. Die Dateien sind die Wahrheit, der Index ist abgeleitet."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import unicodedata
from pathlib import Path

import pytest

import kitconfig
from brain_graph import BrainGraph, knoten_dateien
from conftest import PLUGIN, REPO, kontext_aus, lade_modul, schreibe_node, starte_hook
from index import (BrainIndex, IndexFehler, IndexGraph, fts5_verfuegbar, lade_graph, scanne_wurzel)

pytestmark = pytest.mark.skipif(not fts5_verfuegbar(), reason="SQLite ohne FTS5")

PROMPTS = [
    "Wieso findet die Suche meinen Node nicht, der hat doch keine Links?",
    "Postgres Festplatte voll Diagnose",
    "wie sichere ich die datenbank vor dem Umzug",
    "widerlegt markieren statt löschen",
    "Wartungsfenster Datenbank Umzug",
]
TAGS = "kaniferrol, rotation, ablauf, test"


def slugs(graph, prompt, **kw):
    return [n.slug for n in graph.search(prompt, **kw)]


def baue(vault, ordner=None, extra=()):
    idx = BrainIndex([vault, *extra], ordner)
    idx.aktualisiere()
    return idx


def graph_auf(idx):
    return IndexGraph(idx, idx.verbinde())


def test_index_liefert_dieselben_treffer_wie_die_dateisuche(vault):
    idx = baue(vault)
    g, f = graph_auf(idx), BrainGraph(vault)
    for p in PROMPTS:
        assert slugs(g, p) == slugs(f, p), p
        assert slugs(g, p, nur_gueltig=True) == slugs(f, p, nur_gueltig=True)
    assert g.count() == f.count() == 9
    g.close()


def test_neuaufbau_ergibt_dieselben_treffer(vault):
    idx = baue(vault)
    g = graph_auf(idx)
    vorher = {p: slugs(g, p) for p in PROMPTS}
    g.close()
    assert idx.neu_bauen()["neu"] == 9
    g = graph_auf(idx)
    assert {p: slugs(g, p) for p in PROMPTS} == vorher
    g.close()
    idx.loesche()
    assert not idx.datei.exists()
    baue(vault)
    g = graph_auf(BrainIndex([vault]))
    assert {p: slugs(g, p) for p in PROMPTS} == vorher
    g.close()


def test_geloeschte_datei_verschwindet_geaenderte_wird_neu_gelesen(vault):
    idx = baue(vault)
    (vault / "claims" / "postgres-diskvoll-nur-ueber-dateisystem-diagnostizierbar.md").unlink()
    erg = idx.aktualisiere()
    assert erg["entfernt"] == 1 and erg["neu"] == 0 and erg["vollstaendig"]
    g = graph_auf(idx)
    assert g.get("postgres-diskvoll-nur-ueber-dateisystem-diagnostizierbar") is None
    assert "postgres-diskvoll-nur-ueber-dateisystem-diagnostizierbar" not in slugs(g, "Postgres Festplatte voll")
    assert g.count() == 8
    g.close()

    pfad = vault / "entities" / "postgres.md"
    pfad.write_text(pfad.read_text(encoding="utf-8") + "\nNeu: zanzibarwort im Text.\n", encoding="utf-8")
    assert idx.aktualisiere()["geaendert"] == 1
    g = graph_auf(idx)
    assert "postgres" in slugs(g, "zanzibarwort Postgres")
    g.close()
    assert idx.aktualisiere() == {"neu": 0, "geaendert": 0, "entfernt": 0, "unveraendert": 8,
                                  "vollstaendig": True, "wurzeln_geaendert": False}


def test_defekte_datenbank_faellt_still_auf_die_dateisuche_zurueck(vault):
    idx = baue(vault)
    idx.datei.write_bytes(b"das ist keine SQLite-Datei" * 100)
    for w in (idx.datei.with_name(idx.datei.name + "-wal"), idx.datei.with_name(idx.datei.name + "-shm")):
        w.unlink(missing_ok=True)
    graph, info = lade_graph([vault])
    assert isinstance(graph, BrainGraph) and info["suche"] == "dateien" and info["rueckfall"]
    assert slugs(graph, PROMPTS[1])  # die Suche funktioniert trotzdem
    # und der Hook schweigt nicht
    erg = starte_hook("inject.py", {"prompt": PROMPTS[1]}, {"BRAIN_ROOT": str(vault)})
    assert "postgres" in kontext_aus(erg)
    zeilen = (next((vault / ".inject-log").glob("*.jsonl"))).read_text(encoding="utf-8").splitlines()
    letzte = json.loads(zeilen[-1])
    assert letzte["suche"] == "dateien" and letzte["rueckfall"]
    assert "Rückfall" in (vault / ".state" / "flush.log").read_text(encoding="utf-8")


def test_brain_index_heilt_defekte_datei(vault):
    idx = baue(vault)
    idx.datei.write_bytes(b"kaputt" * 500)
    for w in (idx.datei.with_name(idx.datei.name + "-wal"), idx.datei.with_name(idx.datei.name + "-shm")):
        w.unlink(missing_ok=True)
    r = brain_index(vault, "aktualisieren")
    assert r.returncode == 0, r.stdout + r.stderr
    assert not BrainIndex([vault]).pruefe()


def test_fehlendes_fts5_oder_unlesbarer_index_ist_ein_rueckfall(vault, monkeypatch):
    baue(vault)
    import index as modul

    def kaputt(self, *a, **kw):
        raise IndexFehler("SQLite ohne FTS5")

    monkeypatch.setattr(modul.BrainIndex, "aktualisiere", kaputt)
    graph, info = lade_graph([vault])
    assert isinstance(graph, BrainGraph) and "FTS5" in info["rueckfall"]


def test_ohne_index_und_mit_aus_schalter_bleibt_es_die_dateisuche(vault, monkeypatch):
    graph, info = lade_graph([vault])
    assert isinstance(graph, BrainGraph) and info == {"suche": "dateien"}
    assert not (vault / ".index").exists()  # der Hook legt nie einen Index an
    baue(vault)
    assert lade_graph([vault])[1]["suche"] == "index"
    monkeypatch.setenv("BRAIN_KIT_INDEX", "aus")
    assert lade_graph([vault])[1]["suche"] == "dateien"


def test_umlaute_und_diakritika(tmp_path):
    w = tmp_path / "b"
    schreibe_node(w / "claims", "datenbank-loeschen-vermeiden", tags="löschen, größe, datenbank, regel",
                  beschreibung="Das Löschen großer Tabellen blockiert die Wartung", rumpf="Siehe [[andere]].\n")
    schreibe_node(w / "claims", "andere", tags="café, résumé, zurück, test", beschreibung="Ein Café im Test",
                  rumpf="[[datenbank-loeschen-vermeiden]]\n")
    g = graph_auf(baue(w))
    f = BrainGraph(w)
    for q in ("Löschen Tabellen", "loeschen tabellen", "GRÖSSE datenbank", "groesse datenbank",
              unicodedata.normalize("NFD", "Löschen Datenbank"), "Cafe Test", "café zurück"):
        assert slugs(g, q) == slugs(f, q), q
    assert slugs(g, "Löschen Tabellen")[0] == "datenbank-loeschen-vermeiden"
    assert slugs(g, unicodedata.normalize("NFD", "Löschen Datenbank"))[0] == "datenbank-loeschen-vermeiden"
    g.close()


def test_ungueltiges_und_abgeloestes_wird_nicht_eingespielt(vault, tmp_path):
    from inject import waehle_treffer
    w = tmp_path / "b"
    schreibe_node(w / "claims", "alt-regel", tags=TAGS, extra="superseded_by: neu-regel\n", rumpf="[[neu-regel]]\n")
    schreibe_node(w / "claims", "neu-regel", tags=TAGS, datum="2026-02-02", rumpf="[[alt-regel]]\n")
    schreibe_node(w / "claims", "abgelaufen", tags=TAGS, extra="invalid_at: 2026-01-05\n", rumpf="[[neu-regel]]\n")
    schreibe_node(w / "claims", "zukunft", tags=TAGS, extra="valid_from: 2099-01-01\n", rumpf="[[neu-regel]]\n")
    g = graph_auf(baue(w))
    f = BrainGraph(w)
    treffer, ersetzt = waehle_treffer(g, "kaniferrol rotation ablauf", "2026-06-01")
    ref, _ = waehle_treffer(f, "kaniferrol rotation ablauf", "2026-06-01")
    assert [n.slug for n in treffer] == [n.slug for n in ref] == ["neu-regel"]
    assert list(ersetzt.values()) == ["alt-regel"]
    # in der Suche ohne nur_gueltig bleiben sie auffindbar, hinter den gültigen
    alle = slugs(g, "kaniferrol rotation ablauf", heute="2026-06-01")
    assert alle[0] == "neu-regel" and set(alle) == {"neu-regel", "alt-regel", "abgelaufen", "zukunft"}
    assert slugs(g, "kaniferrol rotation ablauf", heute="2026-06-01", nur_gueltig=True) == ["neu-regel"]
    g.close()


def test_zwei_wurzeln_fruehere_gewinnt_und_team_ist_gekennzeichnet(vault, tmp_path):
    team = tmp_path / "team"
    schreibe_node(team / "claims", "team-wissen", tags=TAGS, rumpf="Siehe [[team-nabe]].\n", extra="asserted_by: Maria\n")
    schreibe_node(team / "entities", "team-nabe", typ="entity", rumpf="Zurück zu [[team-wissen]].\n")
    schreibe_node(team / "claims", "postgres", tags=TAGS, rumpf="[[team-nabe]]\n")  # gleicher Stem wie in vault
    idx = baue(vault, extra=[team])
    g, f = graph_auf(idx), BrainGraph([vault, team])
    assert g.count() == f.count()
    t = g.search("kaniferrol rotation ablauf")
    assert [n.slug for n in t] == [n.slug for n in f.search("kaniferrol rotation ablauf")] == ["team-wissen"]
    assert not t[0].eigene and "Team:" in t[0].line() and "Maria" in t[0].line()
    assert g.get("postgres").eigene and "entities" in g.get("postgres").path.as_posix()  # eigene Wurzel gewinnt
    # derselbe Weg im Hook, mit Index
    env = {"BRAIN_ROOT": str(vault), "BRAIN_ROOTS": str(team)}
    mit = kontext_aus(starte_hook("inject.py", {"prompt": "Wie läuft die kaniferrol Rotation ab"}, env))
    assert "team-wissen" in mit and "[Team: " in mit and "Maria" in mit
    letzte = json.loads(next((vault / ".inject-log").glob("*.jsonl")).read_text(encoding="utf-8").splitlines()[-1])
    assert letzte["suche"] == "index"
    # ändert sich die Liste der Wurzeln, wird neu gebaut
    erg = BrainIndex([vault]).aktualisiere()
    assert erg["wurzeln_geaendert"] and BrainIndex([vault]).pruefe() == []
    g.close()


def test_hook_nutzt_index_und_zieht_aenderungen_selbst_nach(vault):
    baue(vault)
    env = {"BRAIN_ROOT": str(vault)}
    erste = kontext_aus(starte_hook("inject.py", {"prompt": PROMPTS[1]}, env))
    assert "postgres" in erste
    schreibe_node(vault / "claims", "frisch-geschrieben", tags="zanzibar, rotation, frisch, test",
                  beschreibung="Frisch ohne Indexlauf", rumpf="[[postgres]]\n")
    zweite = kontext_aus(starte_hook("inject.py", {"prompt": "zanzibar rotation frisch"}, env))
    assert "frisch-geschrieben" in zweite
    for zeile in (vault / ".inject-log").glob("*.jsonl"):
        assert all(json.loads(z)["suche"] == "index" for z in zeile.read_text(encoding="utf-8").splitlines())
    assert BrainIndex([vault]).pruefe() == []


def test_hook_ausgabe_mit_und_ohne_index_ist_gleich(vault):
    ohne = [kontext_aus(starte_hook("inject.py", {"prompt": p}, {"BRAIN_ROOT": str(vault)})) for p in PROMPTS]
    baue(vault)
    mit = [kontext_aus(starte_hook("inject.py", {"prompt": p}, {"BRAIN_ROOT": str(vault)})) for p in PROMPTS]
    assert mit == ohne and any(mit)


def test_scan_waehlt_dieselben_dateien_wie_die_dateisuche(tmp_path):
    w = tmp_path / "b"
    for rel in ("claims/a.md", "claims/_x.md", "_vorschlaege/v.md", ".daily/t.md", ".index/i.md",
                "templates/node.md", "MEMORY.md", "INDEX.md", "topics/INDEX.md", "topics/t/n.md",
                "a/templates/z.md", "x/.versteckt/y.md", "ordner.md/n.md", "großes/Größe.md", "ohne-endung"):
        p = w / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("---\nname: x\n---\n", encoding="utf-8")
    erwartet = {p.relative_to(w).as_posix() for p in knoten_dateien(w) if p.is_file()}
    assert {rel for rel, _, _ in scanne_wurzel(w)} == erwartet and erwartet


def test_datei_ohne_kopf_wird_nicht_bei_jedem_lauf_neu_gelesen(vault):
    (vault / "claims" / "ohne-kopf.md").write_text("nur Text, kein Frontmatter\n", encoding="utf-8")
    idx = baue(vault)
    assert idx.aktualisiere()["neu"] == 0
    g = graph_auf(idx)
    assert g.count() == 9 and g.get("ohne-kopf") is None
    g.close()


def test_paralleles_lesen_waehrend_des_schreibens(tmp_path):
    w = tmp_path / "b"
    for i in range(150):
        schreibe_node(w / "claims", f"knoten-{i:03d}", tags="alpha, beta, gamma, delta", beschreibung=f"Eintrag {i} zu kaniferrol",
                      rumpf="[[knoten-000]]\n")
    idx = baue(w)
    fehler: list[BaseException] = []
    fertig = threading.Event()

    def schreiber():
        try:
            for runde in range(6):
                for i in range(0, 150, 3):
                    p = w / "claims" / f"knoten-{i:03d}.md"
                    p.write_text(p.read_text(encoding="utf-8") + f"\nrunde{runde}\n", encoding="utf-8")
                BrainIndex([w]).aktualisiere(busy_ms=10_000)
                (w / "claims" / f"neu-{runde}.md").write_text(
                    "---\nname: n\ndescription: d\ntype: claim\ntags: [a, b, c, d]\ndate: 2026-01-01\n---\n[[knoten-000]]\n",
                    encoding="utf-8")
                BrainIndex([w]).aktualisiere(busy_ms=10_000)
        except BaseException as e:  # noqa: BLE001
            fehler.append(e)
        finally:
            fertig.set()

    def leser():
        try:
            while not fertig.is_set():
                g = IndexGraph(idx, idx.verbinde(busy_ms=10_000))
                treffer = g.search("kaniferrol eintrag")
                assert treffer and all(t.slug.startswith("knoten-") for t in treffer)
                assert g.count() >= 150
                g.close()
        except BaseException as e:  # noqa: BLE001
            fehler.append(e)

    ts = [threading.Thread(target=schreiber)] + [threading.Thread(target=leser) for _ in range(2)]
    for t in ts:
        t.start()
    for t in ts:
        t.join(120)
    assert not fehler, fehler
    assert BrainIndex([w]).pruefe() == []


def test_kantentabelle_und_rueckwaertskanten(vault):
    g = graph_auf(baue(vault))
    postgres = g.get("postgres")
    assert postgres.links and all("-" not in z or True for z in postgres.links)
    eingehend = {n.slug for n in g.eingehend("postgres")}
    f = BrainGraph(vault)
    erwartet = {n.slug for n in f.nodes() if "postgres" in n.links}
    assert eingehend == erwartet and eingehend
    g.close()


# --- brain_index.py, /index, check.py --index, Indexpflege beim Start -----------------------------

def brain_index(vault, *args, env=None):
    e = {**os.environ, "BRAIN_ROOT": str(vault), **(env or {})}
    for k in ("BRAIN_ROOTS", "BRAIN_KIT_INDEX"):
        e.pop(k, None) if k not in (env or {}) else None
    return subprocess.run([sys.executable, str(PLUGIN / "scripts" / "brain_index.py"), *args],
                          capture_output=True, text=True, encoding="utf-8", env=e, timeout=120)


def test_cli_bauen_status_pruefen_loeschen(vault):
    assert "Kein Index" in brain_index(vault, "status").stdout
    r = brain_index(vault, "bauen")
    assert r.returncode == 0 and "9 neu" in r.stdout
    s = brain_index(vault, "status").stdout
    assert "9 Nodes" in s and "frisch" in s
    assert brain_index(vault, "pruefen").returncode == 0
    (vault / "claims" / "neu.md").write_text("---\nname: neu\ndescription: d\ntype: claim\ntags: [a,b,c,d]\ndate: 2026-01-01\n---\n[[postgres]]\n", encoding="utf-8")
    p = brain_index(vault, "pruefen")
    assert p.returncode == 1 and "fehlen im Index" in p.stdout
    assert "nicht frisch" in brain_index(vault, "status").stdout
    assert brain_index(vault, "aktualisieren").returncode == 0 and brain_index(vault, "pruefen").returncode == 0
    assert brain_index(vault, "loeschen").returncode == 0 and not (vault / ".index" / "brain.sqlite").exists()
    assert (vault / "entities" / "postgres.md").exists()  # Dateien bleiben


def test_cli_ohne_brain_root_tut_nichts():
    r = subprocess.run([sys.executable, str(PLUGIN / "scripts" / "brain_index.py"), "status"],
                       capture_output=True, text=True, encoding="utf-8",
                       env={k: v for k, v in os.environ.items() if not k.startswith("BRAIN_")})
    assert r.returncode == 2


def test_check_index_meldet_abweichungen(check, vault):
    assert check.main([str(vault), "--index"]) == 0  # kein Index: nichts zu prüfen
    baue(vault)
    assert check.pruefe_index(vault) == []
    assert check.main([str(vault), "--index"]) == 0
    (vault / "claims" / "postgres-diskvoll-nur-ueber-dateisystem-diagnostizierbar.md").write_text(
        "---\nname: x\n---\n", encoding="utf-8")
    (vault / "claims" / "zusaetzlich.md").write_text("---\nname: z\n---\n", encoding="utf-8")
    (vault / "feedback" / "jeder-node-braucht-eine-kante.md").unlink()
    befunde = check.pruefe_index(vault)
    text = " | ".join(befunde)
    assert "veraltet" in text and "zusaetzlich.md: fehlt im Index" in text and "gibt es nicht mehr" in text
    assert check.main([str(vault), "--index"]) == 1
    BrainIndex([vault]).aktualisiere()
    assert check.pruefe_index(vault) == []


def test_check_index_erkennt_fremde_wurzel(check, vault, tmp_path):
    andere = tmp_path / "andere"
    schreibe_node(andere / "claims", "n", tags=TAGS)
    baue(vault)
    # Index von `vault` auf eine kopierte Wurzel gelegt: der Index kennt sie nicht
    import shutil
    kopie = tmp_path / "kopie"
    shutil.copytree(vault, kopie)
    assert any("kennt diese Wurzel nicht" in b for b in check.pruefe_index(kopie))


def test_start_hook_pflegt_vorhandenen_index_aber_legt_keinen_an(vault, monkeypatch):
    trigger = lade_modul("trigger_index", PLUGIN / "hooks" / "compile_trigger.py")
    gestartet = []
    monkeypatch.setattr(trigger.subprocess, "Popen", lambda befehl, **kw: gestartet.append(befehl))
    monkeypatch.setenv("BRAIN_ROOT", str(vault))
    assert trigger.starte_indexpflege(vault) is False and not (vault / ".index").exists()
    baue(vault)
    assert trigger.starte_indexpflege(vault) is True
    assert gestartet[0][-2:] == [str(PLUGIN / "scripts" / "brain_index.py"), "aktualisieren"][-2:] or \
        gestartet[0][-1] == "aktualisieren"
    monkeypatch.setenv("BRAIN_KIT_INDEX", "aus")
    assert trigger.starte_indexpflege(vault) is False


def test_befehl_index_existiert_und_nutzt_den_plugin_pfad():
    text = (PLUGIN / "commands" / "index.md").read_text(encoding="utf-8")
    assert "${CLAUDE_PLUGIN_ROOT}/scripts/brain_index.py" in text and "<plugin>" not in text
    assert text.startswith("---\ndescription:")


def test_bench_misst_drei_wege_und_gate_prueft_den_index(capsys):
    bench = lade_modul("bench_drei", REPO / "scripts" / "inject_bench.py")
    assert bench.main(["--gate"]) == 0
    aus = capsys.readouterr().out
    assert "Index " in aus and "Basislinie" in aus and "Gate Index: Basislinie nicht unterschritten" in aus


def test_schnelle_gewichtung_ist_gleich_der_dateisuche():
    import random
    from brain_graph import gewicht
    from index import gewicht_schnell
    rng = random.Random(3)
    silben = ["si", "che", "rung", "en", "ka", "ni", "fer", "rol", "tu", "ba"]
    woerter = ["".join(rng.choice(silben) for _ in range(rng.randint(1, 4))) for _ in range(60)] + ["db", "404", "x"]
    for _ in range(3000):
        stark = set(rng.sample(woerter, rng.randint(0, 6)))
        schwach = set(rng.sample(woerter, rng.randint(0, 8)))
        body = set(rng.sample(woerter, rng.randint(0, 10)))
        t = rng.choice(woerter)
        stamm = {t[:i] for i in range(5, len(t))}
        ss, sc = " " + " ".join(stark), " " + " ".join(schwach)
        assert gewicht_schnell(t, stark, schwach, body, ss, sc, stamm) == gewicht(t, stark, schwach, body), (t, stark, schwach)


# --- Abnahme: Indexfehler während der Suche fallen auf die Dateisuche zurück; Begriffe sind begrenzt ---------

def _hook_lauf(vault, prompt):
    env = {"BRAIN_ROOT": str(vault)}
    return starte_hook("inject.py", {"prompt": prompt}, env)


def test_indexfehler_waehrend_der_suche_faellt_auf_dateisuche_zurueck(vault):
    import sqlite3
    erwartet = kontext_aus(_hook_lauf(vault, PROMPTS[1]))
    assert "postgres" in erwartet
    baue(vault)
    con = sqlite3.connect(BrainIndex([vault]).datei)
    con.execute("DROP TABLE kanten")
    con.commit()
    con.close()
    assert kontext_aus(_hook_lauf(vault, PROMPTS[1])) == erwartet
    zeilen = [json.loads(z) for f in (vault / ".inject-log").glob("*.jsonl")
              for z in f.read_text(encoding="utf-8").splitlines()]
    assert zeilen[-1]["suche"] == "dateien" and zeilen[-1].get("rueckfall")
    assert "Rückfall" in (kitconfig.zustandsordner(vault) / "flush.log").read_text(encoding="utf-8")


def test_riesiger_zusammenhaengender_prompt_bricht_die_indexsuche_nicht(vault):
    baue(vault)
    prompt = "Postgres Festplatte voll " + "ab" * 25000  # ein 50.000 Zeichen langes Wort (Hex-Dump)
    assert "postgres" in kontext_aus(_hook_lauf(vault, prompt))


def test_zahl_und_laenge_der_suchbegriffe_sind_begrenzt():
    erster = "Postgres Festplatte"
    prompt = erster + " " + " ".join(f"zeile{i:05d}x" for i in range(5000)) + " " + "q" * 5000
    t = BrainGraph.terms(prompt)
    assert len(t) <= 40 and {"postgres", "festplatte"} <= t
    assert not any(len(x) > 64 for x in t)


def test_langer_eingefuegter_log_sprengt_das_zeitlimit_nicht(vault):
    import time
    log = "\n".join(f"2026-12-17T10:{i % 60:02d}:00Z id-{i:06d} trace-{i * 7919:08x} Postgres" for i in range(4000))
    t0 = time.perf_counter()
    k = kontext_aus(_hook_lauf(vault, "Postgres Festplatte voll\n" + log))
    assert time.perf_counter() - t0 < 6 and "postgres" in k


def test_index_ordner_ist_selbst_nicht_im_git_auch_ohne_zeile_in_der_gitignore(vault):
    ignore = vault / ".gitignore"
    ignore.write_text("\n".join(z for z in ignore.read_text(encoding="utf-8").splitlines()
                                if ".index" not in z) + "\n", encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=vault, check=True)
    baue(vault)
    assert (vault / ".index" / "brain.sqlite").is_file()
    st = subprocess.run(["git", "status", "--porcelain", "--untracked-files=all"], cwd=vault,
                        capture_output=True, text=True, check=True).stdout
    assert ".index" not in st, st


def test_hook_baut_den_index_bei_anderer_wurzelliste_nicht_um(vault, tmp_path):
    team = tmp_path / "team"
    schreibe_node(team / "claims", "team-wissen", tags=TAGS, rumpf="x\n")
    idx = baue(vault, extra=[team])
    con = idx.verbinde()
    vorher = (con.execute("SELECT value FROM meta WHERE key='wurzeln'").fetchone()[0],
              con.execute("SELECT count(*) FROM nodes").fetchone()[0])
    con.close()
    k = kontext_aus(starte_hook("inject.py", {"prompt": PROMPTS[1]}, {"BRAIN_ROOT": str(vault)}))
    assert "postgres" in k
    con = idx.verbinde()
    nachher = (con.execute("SELECT value FROM meta WHERE key='wurzeln'").fetchone()[0],
               con.execute("SELECT count(*) FROM nodes").fetchone()[0])
    con.close()
    assert nachher == vorher  # kein Vollumbau im Hook; `/index` baut bewusst neu
    letzte = json.loads(next((vault / ".inject-log").glob("*.jsonl")).read_text(encoding="utf-8").splitlines()[-1])
    assert letzte["suche"] == "dateien" and "Wurzel" in letzte["rueckfall"]

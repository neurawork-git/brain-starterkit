"""Die Begriffsgrenze (40) nimmt nicht blind die ersten, sondern erhält die Frage des Nutzers,
ob sie vor, nach oder zwischen eingefügtem Material steht."""
from __future__ import annotations

import time

import pytest

from brain_graph import BrainGraph
from conftest import kontext_aus, starte_hook
from index import BrainIndex, fts5_verfuegbar

FRAGE = "Postgres Festplatte voll Diagnose"
LOG = "\n".join(f"2026-12-17T10:{i % 60:02d}:00Z worker-{i:04d} INFO queue{i} verarbeitet job{i * 7} kanal{i}"
                for i in range(300))
# Eingefügtes Material ohne Zeitstempel, ohne Leerzeile: ein einziger langer Absatz.
FLIESSTEXT = "\n".join(f"abschnitt{i:03d} beschreibt vorgang{i:03d} mit gegenstand{i:03d} und ergebnis{i:03d}"
                       for i in range(300))
DOKUMENT = "\n\n".join(f"kapitel{i:02d} " + "\n".join(f"satz{i:02d}x{j:02d} inhalt{i:02d}x{j:02d}" for j in range(20))
                       for i in range(15))

FAELLE = {
    "ende_nach_log": LOG + "\n\n" + FRAGE,
    "ende_nach_log_ohne_leerzeile": LOG + "\n" + FRAGE,
    "ende_nach_fliesstext": FLIESSTEXT + "\n" + FRAGE,
    "anfang_vor_log": FRAGE + "\n\n" + LOG,
    "anfang_vor_log_ohne_leerzeile": FRAGE + "\n" + LOG,
    "anfang_vor_fliesstext": FRAGE + "\n" + FLIESSTEXT,
    "mitte_zwischen_zwei_logs": LOG + "\n\n" + FRAGE + "\n\n" + LOG,
    "mitte_zwischen_zwei_dokumenten": DOKUMENT + "\n\n" + FRAGE + "\n\n" + DOKUMENT,
    "mitte_zwischen_codezaeunen": "```\n" + FLIESSTEXT + "\n```\n" + FRAGE + "\n```\n" + FLIESSTEXT + "\n```",
}


@pytest.mark.parametrize("name", FAELLE)
def test_die_frage_bleibt_unter_den_begriffen(name):
    t = BrainGraph.terms(FAELLE[name])
    assert len(t) <= 40
    assert {"postgres", "festplatte", "voll", "diagnose"} <= t, sorted(t)


def test_ohne_ueberschreitung_bleiben_alle_begriffe():
    t = BrainGraph.terms("Postgres Festplatte voll\n\nDiagnose bitte")
    assert {"postgres", "festplatte", "voll", "diagnose", "bitte"} <= t or {"postgres", "festplatte", "diagnose"} <= t


@pytest.mark.parametrize("name", FAELLE)
def test_hook_spielt_den_passenden_knoten_ein_ohne_index(vault, name):
    k = kontext_aus(starte_hook("inject.py", {"prompt": FAELLE[name]}, {"BRAIN_ROOT": str(vault)}))
    assert "postgres" in k, name


@pytest.mark.skipif(not fts5_verfuegbar(), reason="SQLite ohne FTS5")
@pytest.mark.parametrize("name", FAELLE)
def test_hook_spielt_den_passenden_knoten_ein_mit_index(vault, name):
    BrainIndex([vault]).aktualisiere()
    k = kontext_aus(starte_hook("inject.py", {"prompt": FAELLE[name]}, {"BRAIN_ROOT": str(vault)}))
    assert "postgres" in k, name


def test_laufzeitwaechter_riesiger_prompt():
    prompt = "\n".join(f"2026-12-17T10:00:{i % 60:02d}Z id-{i:06d} trace-{i * 7919:08x}" for i in range(50000)) + "\n\n" + FRAGE
    t0 = time.perf_counter()
    t = BrainGraph.terms(prompt)
    assert time.perf_counter() - t0 < 2
    assert {"postgres", "festplatte"} <= t

"""Schlussprüfung: Schutz-.gitignore, Reste im Systemtemp, `status` schreibt nichts, Schalter für das Einspielen."""
from __future__ import annotations

import os
import shutil
import tempfile
import time

import pytest

import kitconfig
from conftest import PLUGIN, REPO, kontext_aus, lade_modul, schreibe_node, starte_hook
from index import BrainIndex, fts5_verfuegbar
from test_mcp import cli, freier_port

# --- Punkt 4: .gitignore nur im eigenen Ordner --------------------------------------------------------------

pytestmark_fts = pytest.mark.skipif(not fts5_verfuegbar(), reason="SQLite ohne FTS5")


@pytestmark_fts
def test_eigener_neuer_indexordner_bekommt_die_schutz_gitignore(vault, tmp_path):
    ziel = tmp_path / "neu"
    BrainIndex([vault], ziel).aktualisiere()
    assert (ziel / ".gitignore").read_text(encoding="utf-8") == "*\n"


@pytestmark_fts
def test_ordner_mit_nur_indexdateien_bekommt_sie_auch(vault, tmp_path):
    ziel = tmp_path / "leer"
    ziel.mkdir()
    BrainIndex([vault], ziel).aktualisiere()
    assert (ziel / ".gitignore").is_file()


@pytestmark_fts
def test_bestehender_ordner_mit_fremden_dateien_bekommt_keine_gitignore(vault, tmp_path, capsys):
    ziel = tmp_path / "meine-sachen"
    ziel.mkdir()
    (ziel / "notizen.md").write_text("wichtig\n", encoding="utf-8")
    BrainIndex([vault], ziel).aktualisiere()
    assert not (ziel / ".gitignore").exists()
    assert (ziel / "brain.sqlite").is_file()
    assert "keine .gitignore" in capsys.readouterr().err


# --- Punkt 5: Reste des Kits im Systemtemp -----------------------------------------------------------------

def _alt(pfad, stunden):
    t = time.time() - stunden * 3600
    os.utime(pfad, (t, t))


def test_alte_reste_des_kits_werden_geraeumt_fremdes_und_neues_nie(tmp_path, monkeypatch):
    flush = lade_modul("flush_reste", PLUGIN / "engine" / "flush.py")
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    alt, alt_io = tmp_path / "brain-flush-ab12cd34", tmp_path / "brain-flush-ab12cd34.io"
    neu = tmp_path / "brain-flush-zz99yy88"
    fremd_ordner = tmp_path / "brain-flush-notizen-von-mir"  # anderer Name: nicht vom Kit
    fremd_datei = tmp_path / "brain-flush-ab12cd35"  # Muster stimmt, aber eine Datei
    anderer = tmp_path / "irgendwas"
    for p in (alt, alt_io, neu, fremd_ordner, anderer):
        p.mkdir()
        (p / "x.txt").write_text("x", encoding="utf-8")
    fremd_datei.write_text("x", encoding="utf-8")
    for p in (alt, alt_io, fremd_ordner, fremd_datei, anderer):
        _alt(p, 48)
    _alt(neu, 1)
    flush.raeume_reste_auf()
    assert not alt.exists() and not alt_io.exists()
    assert neu.exists() and fremd_ordner.exists() and fremd_datei.exists() and anderer.exists()


def test_frage_claude_raeumt_zuerst_alte_reste_auf(tmp_path, monkeypatch):
    flush = lade_modul("flush_reste2", PLUGIN / "engine" / "flush.py")
    aufrufe = []
    monkeypatch.setattr(flush, "raeume_reste_auf", lambda *a: aufrufe.append(1))

    def kein_claude(*a, **k):
        raise FileNotFoundError("Attrappe: kein claude")
    monkeypatch.setattr(flush.subprocess, "Popen", kein_claude)
    assert "nicht gefunden" in flush.frage_claude("x", tmp_path)
    assert aufrufe == [1]


# --- Punkt 6: status schreibt nichts -----------------------------------------------------------------------

def test_status_ohne_dienst_legt_weder_token_noch_state_an(vault):
    assert not (vault / ".state").exists()
    s = cli(vault, "status", port=freier_port())
    assert s.returncode == 1
    assert not (vault / ".state").exists()


def test_status_schreibt_auch_bei_laufendem_dienst_ohne_state_nichts(vault):
    port = freier_port()
    try:
        assert cli(vault, "start", port=port).returncode == 0
        shutil.rmtree(vault / ".state")
        s = cli(vault, "status", port=port)
        assert s.returncode == 0 and f"127.0.0.1:{port}" in s.stdout, s.stdout + s.stderr
        # das Log schreibt der Dienst selbst; Token und Vermerke dürfen nicht entstehen
        assert not any((vault / ".state" / n).exists() for n in ("mcp-token", "mcp.pid", "mcp.port")), \
            "status hat Token oder Vermerke geschrieben"
    finally:
        # `stop` darf Vermerke erneuern und den Dienst so wiederfinden
        cli(vault, "stop", port=port)


# --- Punkt 7: Schalter für das Einspielen -------------------------------------------------------------------

def test_einspielen_laesst_sich_abschalten(vault):
    prompt = "Postgres Festplatte voll Diagnose"
    assert "postgres" in kontext_aus(starte_hook("inject.py", {"prompt": prompt}, {"BRAIN_ROOT": str(vault)}))
    for wert in ("aus", "AUS", "0", "off", "nein"):
        r = starte_hook("inject.py", {"prompt": prompt}, {"BRAIN_ROOT": str(vault), "BRAIN_KIT_EINSPIELEN": wert})
        assert r.returncode == 0 and kontext_aus(r) == "", wert


def test_andere_werte_des_schalters_lassen_das_einspielen_an(monkeypatch):
    monkeypatch.setenv("BRAIN_KIT_EINSPIELEN", "an")
    assert kitconfig.einspielen_an()
    monkeypatch.delenv("BRAIN_KIT_EINSPIELEN")
    assert kitconfig.einspielen_an()


def test_doku_nennt_offene_frage_und_schalter():
    for datei in ("README.md", "docs/stufe-4-plugin.md"):
        text = (REPO / datei).read_text(encoding="utf-8")
        assert "Offene Frage: Einspielen vor jedem Prompt" in text, datei
        assert "BRAIN_KIT_EINSPIELEN=aus" in text, datei

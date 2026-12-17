"""Abnahme 2, Teil A1 und A3: Sichern darf keinen Auszug und keine Position verlieren.

Der Modellaufruf ist immer eine Attrappe. Sie liegt als `claude.cmd` UND als `claude` ohne
Endung in einem eigenen PATH-Ordner, damit nie das echte `claude` startet."""
from __future__ import annotations

import json
import os
import stat
import sys
import time

from conftest import PLUGIN, lade_modul

ATTRAPPE = '''\
import subprocess, sys, os
sys.stdin.read()
# Ein nachlaufender Kindprozess, der den Arbeitsordner als cwd hält (unter Windows: WinError 32
# beim Aufräumen). Er erbt weder stdin noch stdout noch stderr, sonst hinge subprocess.run.
kw = {}
if os.name == "nt":
    kw["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW
subprocess.Popen([sys.executable, "-c", "import time; time.sleep(4)"],
                 stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **kw)
print("**Context:** Antwort der Attrappe")
'''


def baue_attrappe(ordner, skript_text=ATTRAPPE):
    ordner.mkdir(parents=True, exist_ok=True)
    py = ordner / "attrappe.py"
    py.write_text(skript_text, encoding="utf-8")
    (ordner / "claude.cmd").write_text(f'@"{sys.executable}" "{py}" %*\r\n', encoding="utf-8", newline="")
    sh = ordner / "claude"
    sh.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{py}" "$@"\n', encoding="utf-8", newline="\n")
    sh.chmod(sh.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return ordner


def lade_flush(name):
    return lade_modul(name, PLUGIN / "engine" / "flush.py")


def test_antwort_ueberlebt_nachlaufenden_kindprozess(tmp_path, monkeypatch):
    flush = lade_flush("flush_kind")
    monkeypatch.setenv("PATH", str(baue_attrappe(tmp_path / "bin")) + os.pathsep + os.environ["PATH"])
    antwort = flush.frage_claude("**User:** hallo", tmp_path)
    assert antwort == "**Context:** Antwort der Attrappe"


def test_aufraeumfehler_verwirft_die_antwort_nicht(tmp_path, monkeypatch):
    """Plattformunabhängige Fassung: Das Aufräumen scheitert, die Antwort steht trotzdem."""
    flush = lade_flush("flush_aufraeumen")
    monkeypatch.setenv("PATH", str(baue_attrappe(tmp_path / "bin")) + os.pathsep + os.environ["PATH"])
    echt = flush.shutil.rmtree
    aufrufe = []

    def rmtree(pfad, *a, **kw):
        aufrufe.append(kw.get("ignore_errors", False))
        if not kw.get("ignore_errors"):
            raise PermissionError(32, "wird von einem anderen Prozess verwendet")
        return echt(pfad, *a, **kw)

    monkeypatch.setattr(flush.shutil, "rmtree", rmtree)
    assert flush.frage_claude("x", tmp_path).startswith("**Context:**")
    assert aufrufe and aufrufe[0] is False


def starte_main(flush, monkeypatch, vault, auszug, sitzung="s1"):
    monkeypatch.setenv("BRAIN_ROOT", str(vault))
    monkeypatch.setattr(sys, "argv", ["flush.py", str(auszug), sitzung])
    flush.main()


def auszug_mit_position(vault, turns=7, sitzung="s1"):
    ordner = vault / ".state"
    ordner.mkdir(exist_ok=True)
    auszug = ordner / f"flush-end-{sitzung}-20261217-100000.md"
    auszug.write_text("**User:** etwas", encoding="utf-8")
    (ordner / (auszug.name + ".pos")).write_text(json.dumps({"sitzung": sitzung, "turns": turns}))
    return auszug


def stand(vault):
    datei = vault / ".state" / "captured.json"
    return json.loads(datei.read_text(encoding="utf-8")) if datei.exists() else {}


def test_attrappe_mit_kindprozess_ende_zu_ende_auszug_weg_position_vor(tmp_path, vault, monkeypatch):
    flush = lade_flush("flush_e2e")
    monkeypatch.setenv("PATH", str(baue_attrappe(tmp_path / "bin")) + os.pathsep + os.environ["PATH"])
    auszug = auszug_mit_position(vault)
    starte_main(flush, monkeypatch, vault, auszug)
    assert "Antwort der Attrappe" in next((vault / ".daily").glob("*.md")).read_text(encoding="utf-8")
    assert not auszug.exists() and stand(vault) == {"s1": 7}
    assert "Zeichen ins Tageslog" in (vault / ".state" / "flush.log").read_text(encoding="utf-8")


def test_position_rueckt_nicht_vor_wenn_das_modell_scheitert(vault, monkeypatch):
    flush = lade_flush("flush_pos_fehler")
    monkeypatch.setattr(flush, "frage_claude", lambda k, r: "FLUSH_ERROR: rc=1")
    auszug = auszug_mit_position(vault)
    starte_main(flush, monkeypatch, vault, auszug)
    assert auszug.exists() and stand(vault) == {}


def test_position_rueckt_vor_wenn_es_nichts_zu_sichern_gab(vault, monkeypatch):
    flush = lade_flush("flush_pos_ok")
    monkeypatch.setattr(flush, "frage_claude", lambda k, r: "FLUSH_OK")
    auszug = auszug_mit_position(vault)
    starte_main(flush, monkeypatch, vault, auszug)
    assert not auszug.exists() and stand(vault) == {"s1": 7}


def test_unerwartete_ausnahme_im_sicherungspfad_behaelt_den_auszug(vault, monkeypatch):
    flush = lade_flush("flush_ausnahme")

    def kaputt(k, r):
        raise RuntimeError("unerwartet")

    monkeypatch.setattr(flush, "frage_claude", kaputt)
    auszug = auszug_mit_position(vault)
    starte_main(flush, monkeypatch, vault, auszug)
    assert auszug.exists() and stand(vault) == {}
    assert "RuntimeError" in (vault / ".state" / "flush.log").read_text(encoding="utf-8")


def test_tageslog_nicht_schreibbar_behaelt_auszug_und_protokolliert(vault, monkeypatch):
    """A3: `.daily` ist eine Datei, kein Ordner."""
    flush = lade_flush("flush_tageslog")
    monkeypatch.setattr(flush, "frage_claude", lambda k, r: "**Context:** wichtig")
    (vault / ".daily").write_text("ich bin eine Datei", encoding="utf-8")
    auszug = auszug_mit_position(vault)
    starte_main(flush, monkeypatch, vault, auszug)
    assert auszug.exists() and stand(vault) == {}
    log = (vault / ".state" / "flush.log").read_text(encoding="utf-8")
    assert "Auszug bleibt" in log


def test_tageslog_gesperrt_nach_dem_ersten_versuch_klappt_der_zweite(vault, monkeypatch):
    flush = lade_flush("flush_tageslog2")
    monkeypatch.setattr(flush, "frage_claude", lambda k, r: "**Context:** wichtig")
    (vault / ".daily").write_text("blockiert", encoding="utf-8")
    auszug = auszug_mit_position(vault)
    starte_main(flush, monkeypatch, vault, auszug)
    assert auszug.exists()
    (vault / ".daily").unlink()
    starte_main(flush, monkeypatch, vault, auszug)
    assert not auszug.exists() and stand(vault) == {"s1": 7}
    assert "wichtig" in next((vault / ".daily").glob("*.md")).read_text(encoding="utf-8")


def test_skip_compile_schaltet_auch_das_nachholen_ab(vault, monkeypatch):
    """A8: Liegt ein alter Auszug da und ist BRAIN_SKIP_COMPILE gesetzt, startet nichts."""
    trigger = lade_modul("trigger_skip", PLUGIN / "hooks" / "compile_trigger.py")
    auszug = auszug_mit_position(vault)
    alt = time.time() - 3600
    os.utime(auszug, (alt, alt))
    gestartet = []
    monkeypatch.setattr(trigger.subprocess, "Popen", lambda befehl, **kw: gestartet.append(befehl))
    monkeypatch.setenv("BRAIN_ROOT", str(vault))
    monkeypatch.setenv("BRAIN_SKIP_COMPILE", "1")
    monkeypatch.setattr(sys, "stdin", __import__("io").TextIOWrapper(__import__("io").BytesIO(b"{}")))
    trigger.main()
    assert gestartet == []
    monkeypatch.delenv("BRAIN_SKIP_COMPILE")
    monkeypatch.setattr(sys, "stdin", __import__("io").TextIOWrapper(__import__("io").BytesIO(b"{}")))
    trigger.main()
    assert len(gestartet) == 1


ATTRAPPE_PIPE_ERBE = '''\
import subprocess, sys, os
sys.stdin.read()
# Der Kindprozess ERBT stdout/stderr (hält die Pipes offen) und läuft nach der Antwort weiter.
kw = {}
if os.name == "nt":
    kw["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW
subprocess.Popen([sys.executable, "-c", "import time; time.sleep(8)"], stdin=subprocess.DEVNULL, **kw)
print("**Context:** Antwort trotz Pipe-Erbe", flush=True)
'''


def test_kind_mit_geerbten_pipes_haelt_die_fertige_antwort_nicht_auf(tmp_path, monkeypatch):
    flush = lade_flush("flush_pipe_erbe")
    monkeypatch.setattr(flush, "TIMEOUT_S", 4)
    monkeypatch.setenv("PATH", str(baue_attrappe(tmp_path / "bin", ATTRAPPE_PIPE_ERBE)) + os.pathsep + os.environ["PATH"])
    t0 = time.perf_counter()
    antwort = flush.frage_claude("**User:** hallo", tmp_path)
    assert antwort == "**Context:** Antwort trotz Pipe-Erbe", antwort
    assert time.perf_counter() - t0 < 6

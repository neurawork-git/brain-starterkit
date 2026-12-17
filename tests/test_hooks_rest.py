"""Capture-Auszug, Verdichtungs-Auslöser, Linkprüfung, Kopfleser, Promote-Prüfung, Bench."""
from __future__ import annotations

import hashlib
import io
import json
import sys

import pytest

import nodekopf
from conftest import PLUGIN, REPO, kontext_aus, lade_modul, schreibe_node, starte_hook


# --- Capture ---------------------------------------------------------------------------

def test_capture_zieht_nur_text_und_die_letzten_turns(tmp_path):
    capture = lade_modul("capture_a", PLUGIN / "hooks" / "capture.py")
    zeilen = []
    for i in range(40):
        zeilen.append({"message": {"role": "user", "content": f"Frage {i}"}})
        zeilen.append({"message": {"role": "assistant", "content": [
            {"type": "tool_use", "name": "Bash"}, {"type": "text", "text": f"Antwort {i}"}]}})
    zeilen.append({"type": "summary", "summary": "kein Turn"})
    transkript = tmp_path / "t.jsonl"
    transkript.write_text("\n".join(json.dumps(z) for z in zeilen) + "\nkaputte zeile\n", encoding="utf-8")
    kontext, n = capture.ziehe_kontext(transkript)
    assert n == 30
    assert "Antwort 39" in kontext and "Frage 0" not in kontext and "tool_use" not in kontext


def test_capture_ohne_brain_root_und_kind_tun_nichts(tmp_path, vault):
    eingabe = {"session_id": "s", "transcript_path": str(tmp_path / "gibt-es-nicht.jsonl")}
    assert starte_hook("capture.py", eingabe, args=["end"]).returncode == 0
    erg = starte_hook("capture.py", eingabe, {"BRAIN_ROOT": str(vault), "BRAIN_KIT_CHILD": "1"}, ["end"])
    assert erg.returncode == 0 and not (vault / ".state").exists()


def test_capture_zu_kurze_sitzung_beim_kompaktieren_wird_uebersprungen(tmp_path, vault, monkeypatch):
    capture = lade_modul("capture_b", PLUGIN / "hooks" / "capture.py")
    t = tmp_path / "t.jsonl"
    t.write_text(json.dumps({"message": {"role": "user", "content": "hallo"}}), encoding="utf-8")
    gestartet = []
    monkeypatch.setattr(capture, "starte_losgeloest", gestartet.append)
    monkeypatch.setenv("BRAIN_ROOT", str(vault))
    monkeypatch.setattr(sys, "argv", ["capture.py", "compact"])
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(
        json.dumps({"session_id": "s", "transcript_path": str(t)}).encode())))
    capture.main()
    assert gestartet == []


# --- Verdichtungs-Auslöser -------------------------------------------------------------

def test_offene_logs_ohne_heute_und_ohne_verarbeitete(tmp_path):
    trigger = lade_modul("trigger_a", PLUGIN / "hooks" / "compile_trigger.py")
    daily = tmp_path / ".daily"
    daily.mkdir()
    (daily / "2026-12-14.md").write_text("alt", encoding="utf-8")
    (daily / "2026-12-15.md").write_text("verarbeitet", encoding="utf-8")
    (daily / "2026-12-17.md").write_text("heute", encoding="utf-8")
    (daily / "compile-log.md").write_text("kein Tageslog", encoding="utf-8")
    stand = tmp_path / "state.json"
    stand.write_text(json.dumps({"ingested": {"2026-12-15.md": {
        "hash": hashlib.sha256(b"verarbeitet").hexdigest()[:16]}}}), encoding="utf-8")
    assert [p.name for p in trigger.offene_logs(tmp_path, stand, "2026-12-17")] == ["2026-12-14.md"]
    # Ein nachträglich geändertes, schon verarbeitetes Log zählt wieder als offen.
    (daily / "2026-12-15.md").write_text("verarbeitet, aber ergänzt", encoding="utf-8")
    assert [p.name for p in trigger.offene_logs(tmp_path, stand, "2026-12-17")] == [
        "2026-12-14.md", "2026-12-15.md"]


def test_trigger_startet_ohne_rueckstand_nichts(tmp_path, vault):
    erg = starte_hook("compile_trigger.py", {}, {"BRAIN_ROOT": str(vault)})
    assert erg.returncode == 0 and erg.stdout == b""
    assert not (vault / ".state" / "compile.lock").exists()


def test_trigger_mit_rueckstand_startet_und_sperrt(tmp_path, vault, monkeypatch):
    trigger = lade_modul("trigger_b", PLUGIN / "hooks" / "compile_trigger.py")
    (vault / ".daily").mkdir()
    (vault / ".daily" / "2020-01-01.md").write_text("alt", encoding="utf-8")
    gestartet = []

    class Attrappe:
        def __init__(self, befehl, **kw):
            gestartet.append(befehl)

    monkeypatch.setattr(trigger.subprocess, "Popen", Attrappe)
    monkeypatch.setenv("BRAIN_ROOT", str(vault))
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(b"{}")))
    trigger.main()
    trigger.main()  # zweiter Sitzungsstart am selben Morgen: Sperre greift
    assert len(gestartet) == 1 and gestartet[0][1].endswith("compile.py")
    assert (vault / ".state" / "compile.lock").exists()


def test_trigger_skip_variable(tmp_path, vault):
    (vault / ".daily").mkdir()
    (vault / ".daily" / "2020-01-01.md").write_text("alt", encoding="utf-8")
    env = {"BRAIN_ROOT": str(vault), "BRAIN_SKIP_COMPILE": "1"}
    assert starte_hook("compile_trigger.py", {}, env).returncode == 0
    assert not (vault / ".state" / "compile.lock").exists()


def test_compile_prompt_enthaelt_spec_index_und_log(vault):
    compile_ = lade_modul("compile_a", PLUGIN / "engine" / "compile.py")
    (vault / ".daily").mkdir()
    log = vault / ".daily" / "2026-01-01.md"
    log.write_text("# Daily Log\n\n### Session (10:00)\nINHALT-DES-LOGS\n", encoding="utf-8")
    prompt = compile_.baue_prompt(vault.resolve(), log)
    assert "INHALT-DES-LOGS" in prompt and "Compiler-Spezifikation" in prompt
    assert "jeder-node-braucht-eine-kante" in prompt  # aus MEMORY.md
    assert [p.name for p in compile_.tageslogs(vault)] == ["2026-01-01.md"]


# --- Linkprüfung -----------------------------------------------------------------------

def test_linkcheck_meldet_tote_links(vault):
    pfad = schreibe_node(vault / "claims", "neu", rumpf="Gut: [[postgres]]. Tot: [[gibt-es-nicht]].\n")
    erg = starte_hook("linkcheck.py", {"tool_input": {"file_path": str(pfad)}}, {"BRAIN_ROOT": str(vault)})
    kontext = kontext_aus(erg)
    assert "gibt-es-nicht" in kontext and "[[postgres]]" not in kontext


def test_linkcheck_schweigt_bei_gueltigen_links_code_und_fremden_dateien(vault, tmp_path):
    gut = schreibe_node(vault / "claims", "gut", rumpf="[[postgres]] und `[[beispiel]]` und\n```\n[[auch-nicht]]\n```\n")
    env = {"BRAIN_ROOT": str(vault)}
    assert starte_hook("linkcheck.py", {"tool_input": {"file_path": str(gut)}}, env).stdout == b""
    fremd = tmp_path / "anderswo.md"
    fremd.write_text("[[tot]]", encoding="utf-8")
    assert starte_hook("linkcheck.py", {"tool_input": {"file_path": str(fremd)}}, env).stdout == b""
    log = vault / ".daily" / "x.md"
    log.parent.mkdir()
    log.write_text("[[tot]]", encoding="utf-8")
    assert starte_hook("linkcheck.py", {"tool_input": {"file_path": str(log)}}, env).stdout == b""


def test_linkcheck_ohne_brain_root_still(vault):
    pfad = schreibe_node(vault / "claims", "neu", rumpf="[[tot]]\n")
    erg = starte_hook("linkcheck.py", {"tool_input": {"file_path": str(pfad)}})
    assert erg.returncode == 0 and erg.stdout == b""


def test_linkcheck_kennt_ziele_in_zusatzwurzeln(vault, tmp_path):
    team = tmp_path / "team"
    schreibe_node(team / "claims", "team-wissen", rumpf="[[postgres]]\n")
    pfad = schreibe_node(vault / "claims", "neu", rumpf="[[team-wissen]]\n")
    erg = starte_hook("linkcheck.py", {"tool_input": {"file_path": str(pfad)}},
                      {"BRAIN_ROOT": str(vault), "BRAIN_ROOTS": str(team)})
    assert erg.stdout == b""


# --- Kopfleser -------------------------------------------------------------------------

def test_nodekopf_formen():
    text = ('---\nname: a\ndescription: "Mit: Doppelpunkt"\ntype: claim\ntags: [x, "y z", w]\n'
            "date: 2026-01-01 # Kommentar\nmetadata:\n  title: T\n  tags:\n    - m1\n    - m2\n---\nBody [[b]]\n")
    felder, body = nodekopf.parse(text)
    assert felder["description"] == "Mit: Doppelpunkt"
    assert felder["tags"] == ["x", "y z", "w"]
    assert felder["date"] == "2026-01-01"
    assert felder["metadata"] == {"title": "T", "tags": ["m1", "m2"]}
    assert nodekopf.feld(felder, "title") == "T"
    assert body.strip() == "Body [[b]]"


def test_nodekopf_ohne_kopf_und_mit_bom_und_crlf():
    assert nodekopf.parse("kein kopf")[0] is None
    felder, _ = nodekopf.parse("﻿---\r\nname: a\r\ntype: claim\r\n---\r\nx")
    assert felder == {"name": "a", "type": "claim"}


# --- Promote-Prüfung -------------------------------------------------------------------

def test_promote_check(vault, tmp_path, capsys):
    import promote_check
    (vault / ".scrub-terms").write_text("Musterfirma\n", encoding="utf-8")
    pruefung = "reviewed_by: Jonas\nreviewed_at: 2026-12-17\n"
    sauber = schreibe_node(vault / "claims", "sauber", rumpf="[[postgres]]\n", extra=pruefung)
    assert promote_check.main([str(sauber), "--root", str(vault)]) == 0
    schmutzig = schreibe_node(vault / "claims", "schmutzig", extra=pruefung,
                              rumpf="Bei Musterfirma gilt password=hunter2hunter2 [[postgres]]\n")  # scrub-ok  # scrub-ok
    assert promote_check.main([str(schmutzig), "--root", str(vault)]) == 1
    ausgabe = capsys.readouterr().out
    assert "Begriff Nr. 1 der Sperrliste" in ausgabe and "sieht nach einem Zugang aus" in ausgabe
    assert "Musterfirma" not in ausgabe and "hunter2hunter2" not in ausgabe
    ohne_kopf = tmp_path / "x.md"
    ohne_kopf.write_text("nur text", encoding="utf-8")
    assert promote_check.main([str(ohne_kopf)]) == 1


# --- Bench -----------------------------------------------------------------------------

def test_inject_bench_misst_gegen_das_goldset(capsys):
    sys.path.insert(0, str(REPO / "scripts"))
    import inject_bench
    goldset = inject_bench.lies_goldset(REPO / "beispiele" / "goldset-vorlage.md")
    assert len(goldset) == 22  # 20 Positiv- und 2 Negativzeilen
    assert sum(1 for _, erwartet in goldset if not erwartet) == 2
    assert inject_bench.main([]) == 0
    ausgabe = capsys.readouterr().out
    assert "Recall@5:" in ausgabe and "MRR:" in ausgabe
    from brain_graph import BrainGraph
    erg = inject_bench.messe(BrainGraph(REPO / "vault"), goldset)
    # Auf dem Muster-Vault ist 0.9 erreichbar; ein Zufallstreffer läge bei etwa 0.56 (5 von 9).
    assert erg["recall_at_5"] >= 0.9 and erg["mrr"] >= 0.9


def test_inject_bench_zaehlt_verfehlte_treffer(tmp_path):
    sys.path.insert(0, str(REPO / "scripts"))
    import inject_bench
    from brain_graph import BrainGraph
    gold = tmp_path / "g.md"
    gold.write_text("| Prompt | Erwartet |\n|---|---|\n"
                    "| platte voll im container df | `postgres-diskvoll-nur-ueber-dateisystem-diagnostizierbar` |\n"
                    "| kaniferrol zaubertrank | `jeder-node-braucht-eine-kante` |\n", encoding="utf-8")
    erg = inject_bench.messe(BrainGraph(REPO / "vault"), inject_bench.lies_goldset(gold))
    assert erg["n"] == 2 and erg["recall_at_5"] == 0.5
    assert erg["mrr"] == pytest.approx(0.5)


def test_compile_ohne_argumente_laesst_das_heutige_log_aus(vault, tmp_path, monkeypatch):
    import kitconfig
    compile_ = lade_modul("compile_b", PLUGIN / "engine" / "compile.py")
    (vault / ".daily").mkdir()
    heute = kitconfig.heute()
    for name in ("2020-01-01.md", f"{heute}.md", "compile-log.md"):
        (vault / ".daily" / name).write_text("# log\n", encoding="utf-8")
    verarbeitet = []
    monkeypatch.setattr(compile_, "verdichte", lambda root, log, *a: verarbeitet.append(log.name) or True)
    monkeypatch.setenv("BRAIN_ROOT", str(vault))
    monkeypatch.setattr(sys, "argv", ["compile.py"])
    compile_.main()
    assert verarbeitet == ["2020-01-01.md"]
    verarbeitet.clear()
    monkeypatch.setattr(sys, "argv", ["compile.py", "--all"])
    compile_.main()
    assert sorted(verarbeitet) == sorted(["2020-01-01.md", f"{heute}.md"])

"""Einspiel-Hook (UserPromptSubmit) gegen den Beispiel-Vault."""
from __future__ import annotations

import json
import subprocess

import pytest

from conftest import PLUGIN, finde_bash, kontext_aus, schreibe_node, starte_hook

PROMPT_KANTE = "Wieso findet die suche meinen node nicht, der hat doch keine links"


def test_passender_node_wird_eingespielt(vault):
    erg = starte_hook("inject.py", {"prompt": PROMPT_KANTE}, {"BRAIN_ROOT": str(vault)})
    assert erg.returncode == 0
    kontext = kontext_aus(erg)
    assert "jeder-node-braucht-eine-kante" in kontext
    assert kontext.startswith("## Brain-Kontext")


def test_umlaute_im_prompt_kommen_an(vault):
    schreibe_node(vault / "claims", "grosse-aenderung", beschreibung="Wie man Größenänderungen prüft",
                  tags="größenänderung, prüfung, änderung, test", rumpf="Siehe [[postgres]].\n")
    erg = starte_hook("inject.py", {"prompt": "Wie prüfe ich eine Größenänderung am Volume?"},
                      {"BRAIN_ROOT": str(vault)})
    assert "grosse-aenderung" in kontext_aus(erg)


def test_ohne_brain_root_still_nichts(vault):
    erg = starte_hook("inject.py", {"prompt": PROMPT_KANTE})
    assert erg.returncode == 0 and erg.stdout == b"" and erg.stderr == b""


def test_brain_root_zeigt_ins_leere(tmp_path):
    erg = starte_hook("inject.py", {"prompt": PROMPT_KANTE}, {"BRAIN_ROOT": str(tmp_path / "gibt-es-nicht")})
    assert erg.returncode == 0 and erg.stdout == b""


def test_kurzer_prompt_und_kaputte_eingabe(vault):
    env = {"BRAIN_ROOT": str(vault)}
    assert starte_hook("inject.py", {"prompt": "ok"}, env).stdout == b""
    erg = starte_hook("inject.py", "das ist kein json", env)
    assert erg.returncode == 0 and erg.stdout == b""


def test_kindprozess_tut_nichts(vault):
    erg = starte_hook("inject.py", {"prompt": PROMPT_KANTE}, {"BRAIN_ROOT": str(vault), "BRAIN_KIT_CHILD": "1"})
    assert erg.returncode == 0 and erg.stdout == b""


def test_kein_treffer_keine_ausgabe(vault):
    erg = starte_hook("inject.py", {"prompt": "Quantenchromodynamik Gluonenplasma Hadronisierung"},
                      {"BRAIN_ROOT": str(vault)})
    assert erg.stdout == b""


def test_protokoll_ohne_prompt(vault):
    starte_hook("inject.py", {"prompt": PROMPT_KANTE}, {"BRAIN_ROOT": str(vault)})
    logs = list((vault / ".inject-log").glob("*.jsonl"))
    assert len(logs) == 1
    text = logs[0].read_text(encoding="utf-8")
    zeile = json.loads(text.splitlines()[0])
    assert zeile["hits"][0]["slug"] == "jeder-node-braucht-eine-kante"
    assert "keine links" not in text and "Wieso findet" not in text


def test_templates_und_punktordner_werden_nicht_eingespielt(vault):
    (vault / ".daily").mkdir()
    (vault / ".daily" / "x.md").write_text(
        "---\nname: x\ndescription: kaniferrol\ntype: source\ntags: [kaniferrol]\ndate: 2026-01-01\n---\n",
        encoding="utf-8")
    erg = starte_hook("inject.py", {"prompt": "Erzähl mir etwas über kaniferrol bitte"},
                      {"BRAIN_ROOT": str(vault)})
    assert erg.stdout == b""


def test_nachbarn_werden_aufgelistet(vault):
    kontext = kontext_aus(starte_hook("inject.py", {"prompt": "Platte voll im Container, welcher Befehl zeigt die Wahrheit"},
                                      {"BRAIN_ROOT": str(vault)}))
    assert "↳ verknüpft:" in kontext


BASH = finde_bash()


@pytest.mark.skipif(BASH is None, reason="bash nötig")
def test_wrapper_py_sh_startet_den_hook(vault):
    import os
    env = {**{k: v for k, v in os.environ.items() if not k.startswith("BRAIN_")}, "BRAIN_ROOT": str(vault)}
    skript = (PLUGIN / "hooks" / "py.sh").as_posix()
    erg = subprocess.run([BASH, skript, "inject.py"], input=json.dumps({"prompt": PROMPT_KANTE}).encode(),
                         capture_output=True, env=env, timeout=60)
    assert erg.returncode == 0
    assert "jeder-node-braucht-eine-kante" in json.loads(erg.stdout)["hookSpecificOutput"]["additionalContext"]


@pytest.mark.skipif(BASH is None, reason="bash nötig")
def test_wrapper_ohne_skript_oder_python_endet_mit_null():
    skript = (PLUGIN / "hooks" / "py.sh").as_posix()
    assert subprocess.run([BASH, skript], capture_output=True, timeout=30).returncode == 0
    assert subprocess.run([BASH, skript, "gibt-es-nicht.py"], input=b"{}", capture_output=True,
                          timeout=30).returncode == 0


def test_hooks_json_ist_gueltig_und_vollstaendig():
    daten = json.loads((PLUGIN / "hooks" / "hooks.json").read_text(encoding="utf-8"))["hooks"]
    assert set(daten) == {"UserPromptSubmit", "SessionStart", "SessionEnd", "PreCompact", "PostToolUse"}
    for ereignis, eintraege in daten.items():
        for eintrag in eintraege:
            for hook in eintrag["hooks"]:
                assert "${CLAUDE_PLUGIN_ROOT}" in hook["command"]
                assert hook["command"].startswith("bash ")
                ziel = hook["command"].split("py.sh\" ")[1].split()[0]
                assert (PLUGIN / "hooks" / ziel).is_file(), (ereignis, ziel)

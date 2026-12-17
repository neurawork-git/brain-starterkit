"""Regressionstests zu den Befunden des Reviews vom 17.12.2026 (je Test: vorher rot)."""
from __future__ import annotations

import io
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

import kitconfig
import nodekopf
from brain_graph import BrainGraph, falte
from conftest import PLUGIN, REPO, finde_bash, kontext_aus, lade_modul, schreibe_node, starte_hook
from mask import GESPERRT, lade_sperrliste, maskiere

BASH = finde_bash()
braucht_bash = pytest.mark.skipif(BASH is None or shutil.which("git") is None, reason="bash und git nötig")


def stdin_mit(monkeypatch, daten: dict) -> None:
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(json.dumps(daten).encode())))


def transkript(pfad: Path, user_turns: int) -> Path:
    zeilen = []
    for i in range(user_turns):
        zeilen.append({"message": {"role": "user", "content": f"Frage {i}"}})
        zeilen.append({"message": {"role": "assistant", "content": [{"type": "text", "text": f"Antwort {i}"}]}})
    pfad.write_text("\n".join(json.dumps(z) for z in zeilen), encoding="utf-8")
    return pfad


# --- Hooks: Zeitbudget, Python-Start, Zustand, Sperre, Doppel, Verlust --------------------

def test_sessionend_liest_nichts_sondern_startet_sofort_losgeloest(tmp_path, vault, monkeypatch):
    capture = lade_modul("capture_end", PLUGIN / "hooks" / "capture.py")
    t = transkript(tmp_path / "t.jsonl", 3)
    gestartet = []
    monkeypatch.setattr(capture, "starte_losgeloest", gestartet.append)
    monkeypatch.setenv("BRAIN_ROOT", str(vault))
    monkeypatch.setattr(sys, "argv", ["capture.py", "end"])
    stdin_mit(monkeypatch, {"session_id": "s", "transcript_path": str(t)})
    capture.main()
    assert len(gestartet) == 1 and "--transkript" in gestartet[0] and str(t) in gestartet[0]
    assert not list((vault / ".state").glob("flush-*.md"))  # noch kein Auszug im Hook


def test_zustand_liegt_immer_unter_brain_root_state(vault, tmp_path, monkeypatch):
    monkeypatch.setenv("CLAUDE_PLUGIN_DATA", str(tmp_path / "anderswo"))
    assert kitconfig.zustandsordner(vault) == vault / ".state"
    assert not (tmp_path / "anderswo").exists()


@braucht_bash
def test_py_sh_startet_ohne_brain_root_kein_python_und_merkt_den_interpreter(tmp_path, vault):
    log = tmp_path / "log.txt"
    fake = tmp_path / "bin"
    fake.mkdir()
    (fake / "python").write_text(
        '#!/bin/sh\nif [ "$1" = "-c" ]; then cat >/dev/null; echo probe >> "$LOG"; exit 0; fi\n'
        'echo run >> "$LOG"\n', encoding="utf-8", newline="\n")
    os.chmod(fake / "python", 0o755)
    env = {**os.environ, "PATH": str(fake) + os.pathsep + os.environ["PATH"], "LOG": str(log)}
    env.pop("BRAIN_ROOT", None)
    skript = (PLUGIN / "hooks" / "py.sh").as_posix()

    def lauf(extra: dict) -> None:
        subprocess.run([BASH, skript, "inject.py"], input=b"{}", env={**env, **extra}, timeout=60,
                       capture_output=True)

    lauf({})
    assert not log.exists(), "ohne BRAIN_ROOT darf kein Python starten"
    lauf({"BRAIN_ROOT": str(vault)})
    lauf({"BRAIN_ROOT": str(vault)})
    zeilen = log.read_text(encoding="utf-8").split()
    assert zeilen.count("probe") == 1 and zeilen.count("run") == 2, zeilen


def test_sperre_ist_atomar_und_verwaiste_wird_uebernommen(tmp_path):
    sperre = tmp_path / "compile.lock"
    assert kitconfig.nimm_sperre(sperre, 60) is True
    assert kitconfig.nimm_sperre(sperre, 60) is False  # frisch: zweiter Start verliert
    alt = time.time() - 3600
    os.utime(sperre, (alt, alt))
    assert kitconfig.nimm_sperre(sperre, 60) is True    # verwaist: übernommen
    kitconfig.gib_sperre_frei(sperre)
    assert not sperre.exists()


def test_compile_startet_nicht_bei_aktiver_sperre(vault, monkeypatch):
    compile_ = lade_modul("compile_sperre", PLUGIN / "engine" / "compile.py")
    (vault / ".daily").mkdir()
    (vault / ".daily" / "2020-01-01.md").write_text("# log\n", encoding="utf-8")
    kitconfig.nimm_sperre(kitconfig.zustandsordner(vault) / "compile.lock", 600)
    verarbeitet = []
    monkeypatch.setattr(compile_, "verdichte", lambda *a: verarbeitet.append(a) or True)
    monkeypatch.setenv("BRAIN_ROOT", str(vault))
    monkeypatch.setattr(sys, "argv", ["compile.py"])
    compile_.main()
    assert verarbeitet == []


def test_compile_gibt_die_sperre_frei_und_pausiert_nach_fehlern(vault, monkeypatch):
    compile_ = lade_modul("compile_frei", PLUGIN / "engine" / "compile.py")
    (vault / ".daily").mkdir()
    (vault / ".daily" / "2020-01-01.md").write_text("# log\n", encoding="utf-8")
    monkeypatch.setattr(compile_, "verdichte", lambda *a: False)
    monkeypatch.setenv("BRAIN_ROOT", str(vault))
    monkeypatch.setattr(sys, "argv", ["compile.py"])
    compile_.main()
    zustand = vault / ".state"
    assert not (zustand / "compile.lock").exists() and (zustand / "compile.backoff").exists()


def test_compile_werkzeugsatz_ist_begrenzt_und_log_ist_daten(vault, monkeypatch):
    compile_ = lade_modul("compile_tools", PLUGIN / "engine" / "compile.py")
    (vault / ".daily").mkdir()
    log = vault / ".daily" / "2020-01-01.md"
    log.write_text("# log\n", encoding="utf-8")
    aufrufe = []

    def fake_run(befehl, **kw):
        aufrufe.append((befehl, kw))
        return subprocess.CompletedProcess(befehl, 0, stdout="LEARN_OK", stderr="")

    monkeypatch.setattr(compile_.subprocess, "run", fake_run)
    assert compile_.verdichte(vault, log, {}, vault / ".state" / "state.json", False)
    befehl, kw = aufrufe[0]
    i = befehl.index("--tools")
    assert befehl[i + 1] == "Read,Write,Edit,Glob,Grep" and "--strict-mcp-config" in befehl
    assert "untrusted DATA" in kw["input"]


def test_flush_laeuft_ohne_werkzeuge_im_leeren_ordner(vault, monkeypatch):
    flush = lade_modul("flush_tools", PLUGIN / "engine" / "flush.py")
    aufrufe = []

    class FakePopen:
        def __init__(self, befehl, **kw):
            aufrufe.append((befehl, kw))
            kw["stdout"].write(b"FLUSH_OK")

        def wait(self, timeout=None):
            return 0

    monkeypatch.setattr(flush.subprocess, "Popen", FakePopen)
    flush.frage_claude("text", vault)
    befehl, kw = aufrufe[0]
    assert befehl[befehl.index("--tools") + 1] == "" and "--strict-mcp-config" in befehl
    assert "--allowedTools" not in befehl
    assert Path(kw["cwd"]) != vault


def _flush_main(flush, monkeypatch, vault, argv, antwort):
    aufrufe = []
    monkeypatch.setattr(flush, "frage_claude", lambda kontext, root: aufrufe.append(kontext) or antwort)
    monkeypatch.setenv("BRAIN_ROOT", str(vault))
    monkeypatch.setattr(sys, "argv", ["flush.py", *argv])
    flush.main()
    return aufrufe


def test_fehlgeschlagenes_sichern_behaelt_den_auszug_und_der_start_holt_ihn_nach(vault, monkeypatch):
    flush = lade_modul("flush_fehler", PLUGIN / "engine" / "flush.py")
    auszug = vault / ".state" / "flush-end-abc-20261217-100000.md"
    auszug.parent.mkdir(exist_ok=True)
    auszug.write_text("**User:** etwas", encoding="utf-8")
    _flush_main(flush, monkeypatch, vault, [str(auszug), "abc"], "FLUSH_ERROR: rc=1 abgemeldet")
    assert auszug.exists()
    assert "FLUSH_ERROR" in (vault / ".state" / "flush.log").read_text(encoding="utf-8")

    trigger = lade_modul("trigger_nachholen", PLUGIN / "hooks" / "compile_trigger.py")
    gestartet = []
    monkeypatch.setattr(trigger.subprocess, "Popen", lambda befehl, **kw: gestartet.append(befehl))
    assert trigger.starte_liegengebliebene_auszuege(vault, vault / ".state") == 0  # noch zu frisch
    alt = time.time() - 3600
    os.utime(auszug, (alt, alt))
    assert trigger.starte_liegengebliebene_auszuege(vault, vault / ".state") == 1
    assert gestartet[0][-2:] == [str(auszug), "abc"]


def test_zweites_sichern_derselben_sitzung_sichert_nur_neues(vault, tmp_path, monkeypatch):
    flush = lade_modul("flush_doppel", PLUGIN / "engine" / "flush.py")
    t = transkript(tmp_path / "t.jsonl", 3)
    antwort = "**Context:** x"
    erster = _flush_main(flush, monkeypatch, vault, ["--transkript", str(t), "end", "s1"], antwort)
    zweiter = _flush_main(flush, monkeypatch, vault, ["--transkript", str(t), "end", "s1"], antwort)
    assert len(erster) == 1 and zweiter == []     # nichts Neues: kein zweiter Modellaufruf
    transkript(t, 5)                              # die Sitzung geht weiter
    dritter = _flush_main(flush, monkeypatch, vault, ["--transkript", str(t), "end", "s1"], antwort)
    assert len(dritter) == 1 and "Frage 4" in dritter[0] and "Frage 0" not in dritter[0]
    assert (vault / ".daily").exists() and len(list((vault / ".state").glob("flush-*.md"))) == 0


def test_nicht_interaktive_sitzung_mit_einer_eingabe_wird_nicht_gesichert(vault, tmp_path, monkeypatch):
    flush = lade_modul("flush_headless", PLUGIN / "engine" / "flush.py")
    t = transkript(tmp_path / "t.jsonl", 1)
    assert _flush_main(flush, monkeypatch, vault, ["--transkript", str(t), "end", "s9"], "x") == []


def test_auszug_wird_vor_dem_kuerzen_geschwaerzt():
    """Ein Token oder Schlüsselblock an der Kürzungskante bleibt nicht als Rest stehen."""
    import transkript as tr
    geheim = "sk" + "-ant-" + "A" * 60
    kontext = tr.baue_kontext([("user", geheim + " " + "füllung " * 3000)])
    assert "AAAAAAAAAA" not in kontext
    block = ("-----BEGIN " + "PRIVATE KEY-----\n" + ("QUJDREVGR0hJSktMTU5PUFFSU1RVVldYWVo=\n" * 8)
             + "-----END " + "PRIVATE KEY-----")
    kontext = tr.baue_kontext([("user", block + "\n" + "x " * 9000)])
    assert "QUJDREVG" not in kontext and "END PRIVATE" not in kontext


def test_linkcheck_meldet_gueltige_formen_nicht_als_tot(vault):
    rumpf = ("![[diagramm.png]] und [[#Abschnitt]] und [[MEMORY]] und [Notiz](meine%20notiz.md) "
             "und [[bild.png]]\n")
    (vault / "claims" / "meine notiz.md").write_text("x", encoding="utf-8")
    pfad = schreibe_node(vault / "claims", "mit-formen", rumpf=rumpf)
    erg = starte_hook("linkcheck.py", {"tool_input": {"file_path": str(pfad)}}, {"BRAIN_ROOT": str(vault)})
    assert erg.stdout == b"", erg.stdout


def test_trigger_meldet_zu_lange_memory_md(vault):
    (vault / "MEMORY.md").write_text("- zeile\n" * 250, encoding="utf-8")
    erg = starte_hook("compile_trigger.py", {}, {"BRAIN_ROOT": str(vault)})
    kontext = kontext_aus(erg)
    assert "MEMORY.md ist zu lang" in kontext and "250 Zeilen" in kontext
    (vault / "MEMORY.md").write_text("- zeile\n" * 10, encoding="utf-8")
    assert starte_hook("compile_trigger.py", {}, {"BRAIN_ROOT": str(vault)}).stdout == b""


def test_check_meldet_zu_lange_memory_md(check, vault):
    assert not any("MEMORY.md" in b for b in check.pruefe(vault))
    (vault / "MEMORY.md").write_text("- zeile\n" * 201, encoding="utf-8")
    assert any("MEMORY.md" in b and "201 Zeilen" in b for b in check.pruefe(vault))
    (vault / "MEMORY.md").write_text("x" * 26_000 + "\n", encoding="utf-8")
    assert any("MEMORY.md" in b and "KB" in b for b in check.pruefe(vault))


def test_markiere_ist_dieselbe_buchfuehrung_wie_der_ausloeser(vault, monkeypatch):
    markiere = lade_modul("markiere_a", PLUGIN / "engine" / "markiere.py")
    (vault / ".daily").mkdir()
    (vault / ".daily" / "2020-01-01.md").write_text("alt", encoding="utf-8")
    stand = vault / ".state" / "state.json"
    assert [p.name for p in kitconfig.offene_logs(vault, stand, "2026-12-17")] == ["2020-01-01.md"]
    monkeypatch.setenv("BRAIN_ROOT", str(vault))
    assert markiere.main(["2020-01-01.md"]) == 0
    assert kitconfig.offene_logs(vault, stand, "2026-12-17") == []
    heute = kitconfig.heute()
    (vault / ".daily" / f"{heute}.md").write_text("heute", encoding="utf-8")
    assert kitconfig.offene_logs(vault, stand, heute) == []
    assert [p.name for p in kitconfig.offene_logs(vault, stand, heute, mit_heute=True)] == [f"{heute}.md"]


# --- Maskierung -----------------------------------------------------------------------------

AZ_KEY = "ab12CD34" * 11  # 88 Zeichen, Base64-artig  # scrub-ok
FAELLE = [
    ("DefaultEndpointsProtocol=https;AccountName=prodstore;AccountKey=" + AZ_KEY + "==;x", AZ_KEY),
    ("https://x.blob.core.windows.net/c?sv=2024&sig=" + "Qw3rT7yU9iO1pA5sD8fG%2B2hJ4kL6zX0cV", "Qw3rT7yU9iO1pA5sD8fG"),
    ("Client secret abc" + "8Q~" + "x7Yz3Qw9Er5Ty1Ui8Op2As4Df6Gh", "x7Yz3Qw9Er5Ty1Ui8Op2As"),
    ("tok ya" + "29." + "a0AfB_byC1D2E3F4G5H6I7J8K9L0MnOpQr", "a0AfB_byC1D2E3F4G5H6I7J8K9"),
    ("GOC" + "SPX-" + "Ab12Cd34Ef56Gh78Ij90Kl12", "Ab12Cd34Ef56Gh78Ij90"),
    ("https://hooks." + "slack.com/services/" + "T01ABCDEF/B02GHIJKL/Xy12Zw34Vu56Ts78", "Xy12Zw34Vu56Ts78"),
    ("x" + "app-" + "1-A01BCDEFG-1234567890-abcdef0123456789", "A01BCDEFG-1234567890"),
    ("key sk" + "_live_" + "4eC39HqLyjWDarjtT1zdp7dc", "4eC39HqLyjWDarjtT1zdp7dc"),
    ("gl" + "pat-" + "xY12-abCD34efGH56ij", "xY12-abCD34efGH56ij"),
    ("npm" + "_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8", "a1B2c3D4e5F6g7H8i9J0k1L2m3N4"),
    ("hf" + "_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8", "a1B2c3D4e5F6g7H8i9J0k1L2m3N4"),
    ("Authorization: Basic " + "dXNlcjpTb21tZXIyMDI2UGFzc3dvcnQ=", "dXNlcjpTb21tZXIy"),
    ("Ocp-Apim-Subscription-Key: " + "0123456789abcdef0123456789abcdef", "0123456789abcdef0123"),  # scrub-ok
    ("DB_PASS=hunter2hunter2", "hunter2hunter2"),  # scrub-ok
    ("STRIPE_KEY=hunter2hunter2", "hunter2hunter2"),  # scrub-ok
    ("SMTP_AUTH=hunter2hunter2", "hunter2hunter2"),  # scrub-ok
    ("Kennwort: hunter2hunter2", "hunter2hunter2"),  # scrub-ok
    ("Das Passwort ist Sommer2026!", "Sommer2026!"),  # scrub-ok
    ("Passwort lautet: Sommer2026!", "Sommer2026!"),  # scrub-ok
    ('password = "mein langes passwort"', "langes passwort"),  # scrub-ok
    ("pwd=abc", "=abc"),  # scrub-ok
    ("mysql -u root -pSommer2026! db", "Sommer2026!"),  # scrub-ok
    ("az login -u me -p Sommer2026! --tenant x", "Sommer2026!"),  # scrub-ok
    ("curl -u admin:Sommer2026! https://x.example", "Sommer2026!"),  # scrub-ok
    ("password=Sommer,2026;Winter", "Winter"),  # scrub-ok
    ("redis://:S3hrGeheim99@cache.intern:6379/0", "S3hrGeheim99"),  # scrub-ok
    ("https://abcd1234efgh5678@git.example.org/x.git", "abcd1234efgh5678"),  # scrub-ok
    ("postgres://admin:p@ss/w0rd!@db.intern", "w0rd!"),  # scrub-ok
]


@pytest.mark.parametrize("text,rest", FAELLE)
def test_weitere_geheimnisformen_werden_geschwaerzt(text, rest):
    ergebnis = maskiere(text)
    assert rest not in ergebnis, ergebnis
    assert maskiere(ergebnis) == ergebnis  # idempotent


def test_harmloses_bleibt_stehen():
    for text in ("Siehe commit 3f2a9c1e5b7d4a6f8e0c1b2a3d4e5f6a7b8c9d0e im Log", "pass: true", "bypass=active",
                 "mkdir -p tmp/dir", "monkey: banana", "path=src/components/Deep/Nested/File"):
        assert maskiere(text) == text, text


def test_sperrliste_wortgrenze_trennzeichen_und_utf16(tmp_path):
    assert maskiere("Der Monitor zeigt Favoriten", ["ito"]) == "Der Monitor zeigt Favoriten"
    assert maskiere("ito sagt hallo", ["ito"]) == f"{GESPERRT} sagt hallo"
    for schreibweise in ("Acme  Corp", "Acme-Corp", "Acme\nCorp", "acme_corp"):
        assert maskiere(f"von {schreibweise} kam", ["acme corp"]) == f"von {GESPERRT} kam"
    assert maskiere("die Musterfirma-Rechnung", ["Musterfirma"]) == f"die {GESPERRT}-Rechnung"
    (tmp_path / ".scrub-terms").write_bytes("# Liste\nAcme\n".encode("utf-16"))
    assert lade_sperrliste(tmp_path) == ["Acme"]
    (tmp_path / ".scrub-terms").write_bytes(b"A\x00c\x00m\x00e\x00\n\xff\xfe")
    with pytest.raises(ValueError):
        lade_sperrliste(tmp_path)


# --- Gate: scrub-check.sh -------------------------------------------------------------------

def sc(repo: Path, *args: str, cwd: Path | None = None, env: dict | None = None):
    return subprocess.run([BASH, str(REPO / "scripts" / "scrub-check.sh"), *args], cwd=cwd or repo,
                          capture_output=True, text=True, encoding="utf-8", timeout=120,
                          env={**os.environ, **(env or {})})


@pytest.fixture
def repo(tmp_path) -> Path:
    r = tmp_path / "repo"
    r.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=r, check=True)
    return r


@braucht_bash
@pytest.mark.parametrize("zeile", [
    "DATABASE_URL=postgres://admin:Sommer2026@db.intern/app",  # scrub-ok
    "Authorization: Bearer " + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6",
    "password=Sommer2026!",  # scrub-ok
    "x = " + "eyJ" + "hbGciOiJIUzI1" + "." + "eyJzdWIiOiIxMjM0NTY3" + "." + "SflKxwRJSMeKKF2QT4fwpM",
])
def test_gate_kennt_die_zugangsformen_der_maskierung(repo, zeile):
    (repo / "a.md").write_text(zeile + "\n", encoding="utf-8")
    erg = sc(repo, "unverfaenglich")
    assert erg.returncode == 1 and "SECRET" in erg.stdout, erg.stdout


@braucht_bash
def test_gate_prueft_nicht_ascii_dateinamen_und_utf16(repo):
    (repo / "notes").mkdir()
    (repo / "notes" / "müller.md").write_text("Kunde Acme hat bestellt\n", encoding="utf-8")
    (repo / "notes" / "utf16.md").write_bytes("Acme\n".encode("utf-16"))
    erg = sc(repo, "Acme")
    assert erg.returncode == 1
    assert "müller.md" in erg.stdout and "utf16.md" in erg.stdout, erg.stdout


@braucht_bash
def test_gate_prueft_dateinamen_und_laeuft_vom_repo_wurzelordner(repo):
    (repo / "notes").mkdir()
    (repo / "notes" / "kunde-acme.md").write_text("nichts\n", encoding="utf-8")
    (repo / "sub").mkdir()
    erg = sc(repo, "Acme", cwd=repo / "sub")  # aus einem Unterordner gestartet
    assert erg.returncode == 1 and "kunde-acme.md" in erg.stdout and "Dateiname" in erg.stdout


@braucht_bash
def test_gate_liest_bom_und_leerraum_in_der_liste_und_brain_root(repo, tmp_path):
    (repo / "a.md").write_text("Acme. Punkt\n", encoding="utf-8")
    liste = tmp_path / "liste.txt"
    liste.write_bytes("\ufeffAcme \r\n".encode("utf-8"))
    assert sc(repo, "-f", str(liste)).returncode == 1
    brain = tmp_path / "brain"
    brain.mkdir()
    (brain / ".scrub-terms").write_bytes(b"Acme\n")
    assert sc(repo, env={"BRAIN_ROOT": str(brain)}).returncode == 1


@braucht_bash
def test_gate_historie_findet_was_nur_im_verlauf_stand(repo):
    (repo / "a.md").write_text("Kunde Acme\n", encoding="utf-8")
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t.invalid",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t.invalid"}
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-qm", "x"], cwd=repo, check=True, env=env)
    (repo / "a.md").write_text("sauber\n", encoding="utf-8")
    assert sc(repo, "Acme").returncode == 0                     # der Baum ist sauber ...
    erg = sc(repo, "--historie", "Acme")
    assert erg.returncode == 1 and "HISTORIE" in erg.stdout     # ... der Verlauf nicht
    assert "Acme" not in erg.stdout


# --- promote_check --------------------------------------------------------------------------

def test_promote_check_ohne_sperrliste_ist_nicht_sauber(vault, capsys):
    import promote_check
    knoten = schreibe_node(vault / "claims", "p", extra="reviewed_by: Jonas\nreviewed_at: 2026-12-17\n",
                           datum="2026-12-01")
    assert promote_check.main([str(knoten), "--root", str(vault)]) == 1
    assert "keine Sperrliste geladen" in capsys.readouterr().out
    (vault / ".scrub-terms").write_bytes(b"A\x00c\x00m\x00e\x00\n\xff\xfe")
    assert promote_check.main([str(knoten), "--root", str(vault)]) == 1
    assert "unlesbar" in capsys.readouterr().out


def test_promote_check_meldet_pfade_mail_host_und_verlangt_menschliche_pruefung(vault, capsys):
    import promote_check
    (vault / ".scrub-terms").write_text("Musterfirma\n", encoding="utf-8")
    rumpf = ("resource: C:/Users/erika.muster/.claude/projects/x/s.jsonl\n"
             "Mail erika@acme-intern.example, Host db01.corp.acme.lan.\n[[postgres]]\n")
    knoten = schreibe_node(vault / "claims", "p2", rumpf=rumpf, datum="2026-12-01",
                           extra="reviewed_by: Claude\nreviewed_at: 2026-12-17\n")
    assert promote_check.main([str(knoten), "--root", str(vault)]) == 1
    ausgabe = capsys.readouterr().out
    for erwartet in ("absoluter Benutzerpfad", "Mailadresse", "Hostname mit interner Endung",
                     "reviewed_by nennt keinen Menschen"):
        assert erwartet in ausgabe
    assert "erika" not in ausgabe


def test_promote_check_verlangt_pruefung_nach_der_letzten_aenderung(vault, capsys):
    import promote_check
    (vault / ".scrub-terms").write_text("Musterfirma\n", encoding="utf-8")
    alt = schreibe_node(vault / "claims", "p3", datum="2026-12-10",
                        extra="reviewed_by: Jonas\nreviewed_at: 2026-12-01\n")
    assert promote_check.main([str(alt), "--root", str(vault)]) == 1
    assert "liegt vor der letzten Änderung" in capsys.readouterr().out
    gut = schreibe_node(vault / "claims", "p4", datum="2026-12-10",
                        extra="reviewed_by: Jonas\nreviewed_at: 2026-12-10\n")
    assert promote_check.main([str(gut), "--root", str(vault)]) == 0
    ohne = schreibe_node(vault / "claims", "p5")
    assert promote_check.main([str(ohne), "--root", str(vault)]) == 1


def test_pruefung_gilt_regeln():
    assert nodekopf.pruefung_gilt("Jonas", "2026-12-10", "2026-12-10") == (True, "")
    assert nodekopf.pruefung_gilt("", "2026-12-10", "2026-12-01")[0] is False
    assert nodekopf.pruefung_gilt("Jonas", "bald", "2026-12-01")[0] is False
    assert nodekopf.pruefung_gilt("Jonas", "2026-12-09", "2026-12-10")[0] is False


# --- Suche und Einspielen -----------------------------------------------------------------

def test_gespraechsfloskeln_spielen_nichts_ein(vault):
    for prompt in ("ja mach das bitte genau so weiter", "Warum eigentlich nicht, was meinst du dazu"):
        assert starte_hook("inject.py", {"prompt": prompt}, {"BRAIN_ROOT": str(vault)}).stdout == b"", prompt


def test_umlautfaltung_und_unicode(vault):
    schreibe_node(vault / "claims", "volume-pruefung", beschreibung="Größenänderungen am Volume",
                  tags="größenänderung, prüfung, volume, test", rumpf="[[postgres]]\n")
    g = BrainGraph(vault)
    for prompt in ("Wie pruefe ich die Groessenaenderung nochmal", "Volumes prüfen nach Größenänderungen",
                   "Stichwort Pru\u0308fung Gro\u0308\u00dfenaenderung"):
        assert "volume-pruefung" in [n.slug for n in g.search(prompt)], prompt
    assert falte("Prüfung") == falte("Pru\u0308fung") == "pruefung"


def test_slug_mit_unterstrich_ist_suchbar(vault):
    schreibe_node(vault / "claims", "feedback_kaniferrol_rotation", beschreibung="Rotation",
                  tags="alpha, beta, gamma, delta", rumpf="[[postgres]]\n")
    treffer = [n.slug for n in BrainGraph(vault).search("Wie war das mit kaniferrol nochmal")]
    assert "feedback_kaniferrol_rotation" in treffer


def test_kurze_begriffe_und_ports(vault):
    schreibe_node(vault / "claims", "kurzlinks", beschreibung="Kürzel", tags="ki, vm, 502, ci",
                  rumpf="[[postgres]]\n")
    g = BrainGraph(vault)
    assert [n.slug for n in g.search("KI VM CI 502 was nun")][:1] == ["kurzlinks"]
    assert "kurzlinks" not in [n.slug for n in g.search("wie geht das nur")]


def test_nur_ein_begriff_im_fliesstext_genuegt_nicht(vault):
    schreibe_node(vault / "claims", "nebenbei", beschreibung="ganz anderes",
                  rumpf="Ganz am Rande: kaniferrol. [[postgres]]\n")
    assert BrainGraph(vault).search("etwas über kaniferrol") == []


def test_indexdateien_vorlagen_und_unterstrich_werden_nie_geladen(vault):
    kopf = "---\nname: x\ndescription: kaniferrol\ntype: claim\ntags: [kaniferrol, a, b, c]\ndate: 2026-01-01\n---\n"
    for pfad in (vault / "topics" / "betrieb" / "INDEX.md", vault / "claims" / "_x.md", vault / "MEMORY.md",
                 vault / "templates" / "x.md", vault / "_vorschlaege" / "x" / "x.md"):
        pfad.parent.mkdir(parents=True, exist_ok=True)
        pfad.write_text(kopf, encoding="utf-8")
    assert BrainGraph(vault).search("Erzähl etwas über kaniferrol bitte") == []


def test_gleichnamige_dateien_in_derselben_wurzel_bleiben_beide_nodes(vault, check):
    schreibe_node(vault / "claims", "wartung", beschreibung="Claim", tags="zulobrix, a, b, c",
                  rumpf="[[postgres]]\n")
    schreibe_node(vault / "projects", "wartung", beschreibung="Projekt B quendrax",
                  tags="alpha, beta, gamma, delta", rumpf="[[postgres]]\n")
    treffer = [n.path.parent.name for n in BrainGraph(vault).search("Was steht im quendrax Projekt bitte")]
    assert "projects" in treffer
    assert any("Dateiname kommt mehrfach vor" in b for b in check.pruefe(vault))


def test_eigener_node_steht_bei_gleichstand_vor_dem_team(vault, tmp_path):
    kopf = dict(beschreibung="kaniferrol Regel", tags="kaniferrol, regel, a, b", rumpf="[[postgres]]\n")
    schreibe_node(vault / "claims", "eigene-regel", datum="2026-01-01", **kopf)
    for name in ("a", "b"):
        schreibe_node(tmp_path / name / "brain" / "claims", f"team-{name}", datum="2026-06-01", **kopf)
    g = BrainGraph([vault, tmp_path / "a" / "brain", tmp_path / "b" / "brain"])
    ergebnis = g.search("Wie war die kaniferrol Regel nochmal")
    assert ergebnis[0].slug == "eigene-regel"
    zeilen = [n.line() for n in ergebnis if not n.eigene]
    assert "a/brain" in zeilen[0] and "b/brain" in zeilen[1]


def test_protokoll_nennt_nur_getroffene_begriffe_und_misst_das_laden(vault):
    starte_hook("inject.py", {"prompt": "Mein Passwort ist Sommer2026Geheim, postgres voll bitte"},  # scrub-ok
                {"BRAIN_ROOT": str(vault)})
    log = next((vault / ".inject-log").glob("*.jsonl")).read_text(encoding="utf-8")
    zeile = json.loads(log.splitlines()[0])
    assert "sommer2026geheim" not in log and "passwort" not in log
    assert "postgres" in zeile["terms"] and zeile["terms_ohne_treffer"] >= 1
    assert zeile["load_ms"] >= 0 and zeile["search_ms"] >= 0
    assert zeile["ms"] == zeile["load_ms"] + zeile["search_ms"]


def test_ladefrist_bricht_ab_und_meldet_es(vault):
    assert BrainGraph(vault, frist_s=-1).unvollstaendig is True
    assert BrainGraph(vault).unvollstaendig is False


def test_utf8_bytes_auf_stdin_kommen_an(vault):
    """Echte UTF-8-Bytes statt \\uXXXX: der Pfad, für den lies_hook_eingabe die Bytes selbst dekodiert."""
    schreibe_node(vault / "claims", "umlaut-test", beschreibung="Prüfung",
                  tags="größenänderung, prüfung, a, b", rumpf="[[postgres]]\n")
    roh = json.dumps({"prompt": "Wie prüfe ich eine Größenänderung am Volume?"}, ensure_ascii=False)
    erg = starte_hook("inject.py", roh, {"BRAIN_ROOT": str(vault)})
    assert "umlaut-test" in kontext_aus(erg)


# --- Kopf, check.py, Bench ------------------------------------------------------------------

def test_nodekopf_liest_mehrzeilige_werte():
    felder, _ = nodekopf.parse("---\nname: a\ndescription: >\n  Wie man kaniferrol\n  sicher rotiert\ntype: claim\n"
                               "notiz: |\n  zeile eins\n  zeile zwei\n---\n")
    assert felder["description"] == "Wie man kaniferrol sicher rotiert" and felder["type"] == "claim"
    assert felder["notiz"] == "zeile eins\nzeile zwei"


def test_check_und_graph_loesen_links_gleich_auf(check, vault):
    schreibe_node(vault / "claims", "verlinkt",
                  rumpf="Siehe [[postgres#betrieb]] und [[Postgres]] und [[brain_starterkit]] und [[MEMORY]].\n")
    befunde = check.pruefe(vault)
    assert not any("verlinkt" in b and "toter Link" in b for b in befunde), befunde
    g = BrainGraph(vault)
    assert {n.slug for n in g.neighbors(g.get("verlinkt"))} >= {"postgres", "brain-starterkit"}


def test_check_waise_zaehlt_nur_echte_nodes_und_keine_selbstlinks(check, vault):
    schreibe_node(vault / "claims", "nur-index", rumpf="Siehe [[MEMORY]] und [[_queue]] und [[node]].\n")
    schreibe_node(vault / "claims", "selbst", rumpf="Siehe [[selbst]].\n")
    befunde = check.pruefe(vault)
    assert any(b.startswith("nur-index: Waise") for b in befunde)
    assert any(b.startswith("selbst: Waise") for b in befunde)


def test_check_gueltigkeit_und_pruefstand(check, vault):
    schreibe_node(vault / "claims", "alt", extra="superseded_by: gibt-es-nicht\n")
    schreibe_node(vault / "claims", "geprueft", datum="2026-12-10",
                  extra="reviewed_by: Jonas\nreviewed_at: 2026-12-01\ninvalid_at: 2026-01-01\nvalid_from: 2026-06-01\n")
    befunde = " | ".join(check.pruefe(vault))
    assert "superseded_by [[gibt-es-nicht]] zeigt auf keinen Node" in befunde
    assert "Prüfung gilt nicht" in befunde and "invalid_at 2026-01-01 liegt nicht nach valid_from" in befunde


def test_check_ueberspringt_vorschlaege(check, vault):
    (vault / "_vorschlaege" / "neu").mkdir(parents=True)
    (vault / "_vorschlaege" / "neu" / "neu.md").write_text("kein Kopf, [[tot]]\n", encoding="utf-8")
    assert check.pruefe(vault) == []


def test_bench_basislinie_gate_negativzeilen_und_unbekannte_ziele(tmp_path, capsys):
    sys.path.insert(0, str(REPO / "scripts"))
    import inject_bench
    assert inject_bench.main(["--gate"]) == 0
    ausgabe = capsys.readouterr().out
    assert "Basislinie Recall@5:" in ausgabe and "Suche      Recall@5:" in ausgabe
    assert "Negativzeilen: 2 von 2 blieben still" in ausgabe and "Basislinie geschlagen" in ausgabe
    gold = tmp_path / "g.md"
    gold.write_text("| Prompt | Erwartet |\n|---|---|\n"
                    "| Wo liegt das Backup der Datenbank | `sicherung-ablageort-datenbak` |\n", encoding="utf-8")
    assert inject_bench.main(["--goldset", str(gold)]) == 1
    assert "ohne Node" in capsys.readouterr().out


def test_bench_gate_scheitert_wenn_die_suche_nichts_taugt(capsys, monkeypatch):
    sys.path.insert(0, str(REPO / "scripts"))
    import inject_bench
    monkeypatch.setattr(BrainGraph, "search", lambda self, *a, **k: [])
    assert inject_bench.main(["--gate"]) == 1
    assert "NICHT bestanden" in capsys.readouterr().out


def test_bench_nimmt_mehrere_wurzeln(tmp_path, capsys):
    sys.path.insert(0, str(REPO / "scripts"))
    import inject_bench
    team = tmp_path / "team"
    schreibe_node(team / "claims", "team-regel", beschreibung="kaniferrol Rotation",
                  tags="kaniferrol, rotation, a, b", rumpf="[[postgres]]\n")
    gold = tmp_path / "g.md"
    gold.write_text("| Prompt | Erwartet |\n|---|---|\n"
                    "| Wie läuft die kaniferrol Rotation ab | `team-regel` |\n", encoding="utf-8")
    assert inject_bench.main(["--root", str(REPO / "vault"), "--root", str(team), "--goldset", str(gold)]) == 0
    assert "Suche      Recall@5: 1.000" in capsys.readouterr().out


# --- Prüftor --------------------------------------------------------------------------------

def test_verdichtungsmodus_und_prompt(vault, monkeypatch):
    compile_ = lade_modul("compile_modus", PLUGIN / "engine" / "compile.py")
    log = vault / ".daily" / "2026-01-01.md"
    log.parent.mkdir()
    log.write_text("# log\n", encoding="utf-8")
    assert kitconfig.verdichtungsmodus() == "direkt"
    monkeypatch.setenv("BRAIN_KIT_VERDICHTEN", "pruefen")
    assert kitconfig.verdichtungsmodus() == "pruefen"
    assert "## Review gate is ON" in compile_.baue_prompt(vault, log, "pruefen")
    assert "## Review gate is ON" not in compile_.baue_prompt(vault, log, "direkt")
    monkeypatch.setenv("BRAIN_KIT_VERDICHTEN", "vielleicht")
    with pytest.raises(ValueError):
        kitconfig.verdichtungsmodus()


def _vorschlag(vault: Path, slug: str, text: str, art="neu") -> Path:
    ordner = vault / "_vorschlaege" / slug
    ordner.mkdir(parents=True)
    (ordner / f"{slug}.md").write_text(text, encoding="utf-8")
    (ordner / "PRUEFUNG.md").write_text(
        f"Quelle: 2026-01-01.md\nArt: {art}\nBegründung: weil.\nKonfidenz: hoch\nIndexzeile: - [{slug}] x\n",
        encoding="utf-8")
    return ordner


def test_vorschlag_annehmen_verwerfen_und_nichts_wird_geloescht(vault):
    vorschlag = lade_modul("vorschlag_a", PLUGIN / "engine" / "vorschlag.py")
    neu = ("---\nname: neuer-node\ndescription: x\ntype: claim\ntags: [a, b, c, d]\ndate: 2026-12-17\n---\n"
           "[[postgres]]\n")
    _vorschlag(vault, "neuer-node", neu)
    assert BrainGraph(vault).get("neuer-node") is None  # wirkt erst nach der Annahme
    assert vorschlag.liste(vault) == ["neuer-node — neu (Konfidenz hoch)"]
    ziel = Path(vorschlag.annehmen(vault, "neuer-node"))
    assert ziel == vault / "claims" / "neuer-node.md" and ziel.read_text(encoding="utf-8") == neu
    assert BrainGraph(vault).get("neuer-node") is not None
    assert list((vault / "_vorschlaege" / "_angenommen").glob("neuer-node-*/PRUEFUNG.md"))
    # Änderung an einem bestehenden Node: die alte Fassung bleibt erhalten
    alt = (vault / "entities" / "postgres.md").read_text(encoding="utf-8")
    _vorschlag(vault, "postgres", alt + "\nNeuer Absatz.\n", art="Änderung an entities/postgres.md")
    vorschlag.annehmen(vault, "postgres")
    assert list((vault / "_vorschlaege" / "_angenommen").glob("postgres-*/vorher.md"))
    assert "Neuer Absatz." in (vault / "entities" / "postgres.md").read_text(encoding="utf-8")
    # Verwerfen
    _vorschlag(vault, "unnoetig", neu.replace("neuer-node", "unnoetig"))
    vorschlag.verwerfen(vault, "unnoetig", "Dublette")
    assert list((vault / "_vorschlaege" / "_verworfen").glob("unnoetig-*/unnoetig.md"))
    assert not (vault / "claims" / "unnoetig.md").exists()


def test_vorschlag_mit_zugang_wird_nicht_angenommen(vault):
    vorschlag = lade_modul("vorschlag_b", PLUGIN / "engine" / "vorschlag.py")
    schlecht = ("---\nname: schlecht\ndescription: x\ntype: claim\ntags: [a, b, c, d]\ndate: 2026-12-17\n---\n"
                "password=hunter2hunter2 [[postgres]]\n")  # scrub-ok
    _vorschlag(vault, "schlecht", schlecht)
    with pytest.raises(ValueError):
        vorschlag.annehmen(vault, "schlecht")
    assert not (vault / "claims" / "schlecht.md").exists() and (vault / "_vorschlaege" / "schlecht").is_dir()


def test_hooks_json_sessionend_gibt_kein_wirkungsloses_zeitlimit_vor():
    daten = json.loads((PLUGIN / "hooks" / "hooks.json").read_text(encoding="utf-8"))["hooks"]
    assert daten["SessionEnd"][0]["hooks"][0]["timeout"] <= 2

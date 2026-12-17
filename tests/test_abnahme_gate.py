"""Abnahme 2, A2 und A4: Gate und Maskierung teilen sich die Muster; Sperrliste wie in mask.py."""
from __future__ import annotations

import os
import shutil
import subprocess
import time
from pathlib import Path

import pytest

from conftest import REPO, finde_bash, lade_modul, PLUGIN

BASH = finde_bash()
braucht_bash = pytest.mark.skipif(BASH is None or shutil.which("git") is None, reason="bash und git nötig")
AWS = "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY"  # scrub-ok


def gate(repo: Path, *args: str, env: dict | None = None):
    return subprocess.run([BASH, str(REPO / "scripts" / "scrub-check.sh"), *args], cwd=repo,
                          capture_output=True, text=True, encoding="utf-8", timeout=120,
                          env={**os.environ, **(env or {})})


@pytest.fixture
def repo(tmp_path) -> Path:
    r = tmp_path / "repo"
    r.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=r, check=True)
    return r


FORMEN = [
    "DB_PASS=hunter2hunter2",  # scrub-ok
    "db_pass=hunter2hunter2",  # scrub-ok
    "PASSWORD=hunter2hunter2",  # scrub-ok
    "Password: hunter2hunter2",  # scrub-ok
    "API_KEY=abcdef123456",  # scrub-ok
    "ClientSecret=abcdef123456",  # scrub-ok
    "AWS_SECRET_ACCESS_KEY=" + AWS,  # scrub-ok
    "PGPASSWORD=hunter2hunter2 psql",  # scrub-ok
    "Authorization: BEARER " + "A1b2C3d4E5f6G7h8I9j0K1l2",  # scrub-ok
    "Authorization: Basic " + "dXNlcjpTb21tZXIyMDI2UGFzc3dvcnQ=",  # scrub-ok
    "DefaultEndpointsProtocol=https;AccountKey=" + "abcdefghijkl1234567890abcdef",  # scrub-ok
    "mysql -u root -pSommer2026! db",  # scrub-ok
    "secret " + "abc" + "8Q~" + "abcdefghijklmnopqrstuvwxyz0123",  # scrub-ok
    "npm" + "_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8",  # scrub-ok
    "hf" + "_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8",  # scrub-ok
    "https://x.blob.example/c?sig=" + "abcdefghijkl1234567890",  # scrub-ok
    "curl -u admin:Sommer2026! https://x.example",  # scrub-ok
    "sshpass -p Sommer2026! ssh a@b",  # scrub-ok
    "Das Passwort für den Server ist Kx9#mPq2",  # scrub-ok
    "password:\n  Sommer2026Lang",  # scrub-ok
]


@braucht_bash
@pytest.mark.parametrize("zeile", FORMEN)
def test_gate_findet_jede_form_der_maskierung(repo, zeile):
    (repo / "a.md").write_text(zeile + "\n", encoding="utf-8", newline="\n")
    erg = gate(repo, "unverfaenglich")
    assert erg.returncode == 1 and "SECRET  a.md" in erg.stdout, erg.stdout


@braucht_bash
def test_gate_markierte_beispielzeile_zaehlt_nicht_unmarkierte_schon(repo):
    (repo / "a.md").write_text("PGPASSWORD=hunter2hunter2  # scrub-ok\nPGPASSWORD=hunter2hunter2\n",  # scrub-ok
                               encoding="utf-8")
    erg = gate(repo, "unverfaenglich")
    assert "Zeile 2" in erg.stdout and "Zeile 1" not in erg.stdout and "Zeile 2," not in erg.stdout


@braucht_bash
def test_gate_gewoehnlicher_code_und_prosa_bleiben_ruhig(repo):
    (repo / "a.py").write_text("x = sorted(a, key=len)\nkey = id(n)\nPASSWORD_LAENGE = 12\n", encoding="utf-8")  # scrub-ok
    (repo / "b.md").write_text("Das Passwort ist zu kurz.\nDer Schlüssel zum Erfolg ist Übergabe.\n",
                               encoding="utf-8")
    erg = gate(repo, "unverfaenglich")
    assert erg.returncode == 0, erg.stdout


@braucht_bash
def test_gate_historie_acht_commits_ist_schnell_und_findet_zugang_im_verlauf(repo):
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t.invalid",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t.invalid"}
    for i in range(8):
        (repo / f"f{i}.md").write_text(f"Zeile {i}\n" * 50, encoding="utf-8")
        if i == 3:
            (repo / "f3.md").write_text("PASSWORD=hunter2hunter2\n", encoding="utf-8")  # scrub-ok
        subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
        subprocess.run(["git", "commit", "-qm", f"c{i}"], cwd=repo, check=True, env=env)
    (repo / "f3.md").write_text("sauber\n", encoding="utf-8")
    anfang = time.perf_counter()
    erg = gate(repo, "--historie", "unverfaenglich")
    assert time.perf_counter() - anfang < 120
    assert erg.returncode == 1 and "HISTORIE  Zugangsmuster" in erg.stdout, erg.stdout
    assert "hunter2" not in erg.stdout


@braucht_bash
def test_gate_ohne_python_meldet_sich_nie_als_sauber(repo, tmp_path):
    leer = tmp_path / "leer"
    leer.mkdir()
    erg = subprocess.run([BASH, str(REPO / "scripts" / "scrub-check.sh"), "x"], cwd=repo, capture_output=True,
                         text=True, env={"PATH": str(leer), "SYSTEMROOT": os.environ.get("SYSTEMROOT", "")})
    assert erg.returncode != 0 and "sauber" not in erg.stdout


# --- A4: promote_check benutzt die Wortlogik von mask.py -------------------------------------

@pytest.mark.parametrize("schreibweise", ["Acme  Corp", "Acme-Corp", "acme_corp", "ACME CORP"])
def test_promote_check_sperrliste_wie_mask_py(vault, capsys, schreibweise):
    promote = lade_modul("promote_a4", PLUGIN / "scripts" / "promote_check.py")
    (vault / ".scrub-terms").write_text("acme corp\n", encoding="utf-8")
    node = vault / "claims" / "x.md"
    node.write_text(f"---\nname: x\ndescription: d\ntype: claim\ntags: [a, b, c, d]\ndate: 2026-01-01\n---\n"
                    f"Von {schreibweise} kam der Hinweis.\n", encoding="utf-8")
    befunde = promote.pruefe(node, vault)
    assert any("Begriff Nr. 1" in b and "Zeile 8" in b for b in befunde), befunde


def test_promote_check_kurzer_begriff_nur_als_ganzes_wort(vault):
    promote = lade_modul("promote_a4b", PLUGIN / "scripts" / "promote_check.py")
    (vault / ".scrub-terms").write_text("ito\n", encoding="utf-8")
    node = vault / "claims" / "y.md"
    node.write_text("---\nname: y\ndescription: d\ntype: claim\ntags: [a, b, c, d]\ndate: 2026-01-01\n---\n"
                    "Der Monitor zeigt Favoriten.\n", encoding="utf-8")
    assert not any("Begriff" in b for b in promote.pruefe(node, vault))


def test_promote_check_findet_mehrzeiligen_zugang(vault):
    promote = lade_modul("promote_a4c", PLUGIN / "scripts" / "promote_check.py")
    (vault / ".scrub-terms").write_text("irgendwas\n", encoding="utf-8")
    node = vault / "claims" / "z.md"
    node.write_text("---\nname: z\ndescription: d\ntype: claim\ntags: [a, b, c, d]\ndate: 2026-01-01\n---\n"
                    "password:\n  Sommer2026Lang\n", encoding="utf-8")  # scrub-ok
    assert any("Zugang" in b and "Zeile 8" in b for b in promote.pruefe(node, vault))

"""scripts/scrub-check.sh: Sonderzeichen in Begriffen, Schlüssel mit Bindestrichen."""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from conftest import REPO, finde_bash

SCRIPT = REPO / "scripts" / "scrub-check.sh"


BASH = finde_bash()
pytestmark = pytest.mark.skipif(BASH is None or shutil.which("git") is None,
                                reason="bash und git nötig")


def lauf(repo: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run([BASH, str(SCRIPT), *args], cwd=repo, capture_output=True,
                          text=True, encoding="utf-8", timeout=60)


@pytest.fixture
def repo(tmp_path) -> Path:
    r = tmp_path / "repo"
    r.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=r, check=True)
    return r


def datei(repo: Path, name: str, inhalt: str) -> None:
    (repo / name).write_text(inhalt, encoding="utf-8", newline="\n")


def test_sauberer_baum(repo):
    datei(repo, "a.md", "nichts Besonderes\n")
    erg = lauf(repo, "irgendwas")
    assert erg.returncode == 0, erg.stdout + erg.stderr
    assert "sauber" in erg.stdout


def test_begriff_mit_punkt_wird_gefunden(repo):
    datei(repo, "a.md", "Zeile eins\nbetrifft kunde.example hier\n")
    erg = lauf(repo, "kunde.example")
    assert erg.returncode == 1, erg.stdout
    assert "a.md" in erg.stdout and "Zeile 2" in erg.stdout


def test_punkt_ist_kein_joker(repo):
    datei(repo, "a.md", "kundeXexample\n")
    assert lauf(repo, "kunde.example").returncode == 0


@pytest.mark.parametrize("begriff", ["a+b", "x[1]", "(klammer)", "stern*", "dollar$", "p|q", "back\\slash"])
def test_weitere_sonderzeichen_sind_woertlich(repo, begriff):
    datei(repo, "a.md", f"vorher {begriff} nachher\n")
    assert lauf(repo, begriff).returncode == 1


def test_gross_klein_egal(repo):
    datei(repo, "a.md", "MUSTER.Example\n")
    assert lauf(repo, "muster.example").returncode == 1


def test_ausgabe_nennt_den_begriff_nicht(repo):
    datei(repo, "a.md", "geheimname.example\n")
    erg = lauf(repo, "geheimname.example")
    assert erg.returncode == 1
    assert "geheimname" not in erg.stdout + erg.stderr


@pytest.mark.parametrize("schluessel", [
    "sk" + "-" + "A" * 24,
    "sk" + "-proj-" + "abcDEF123_xyz-" * 3,
    "sk" + "-ant-api03-" + "Zz9Yy8Xx7Ww6Vv5Uu4Tt3Ss2",
    "gh" + "p_" + "a1B2c3D4e5F6g7H8i9J0k1L2",
    "github" + "_pat_" + "11ABCDEFG0abcdefghij_klmno",
    "AK" + "IA" + "ABCDEFGHIJKLMNOP",
    "-----BEGIN " + "OPENSSH PRIVATE KEY-----",
])
def test_schluessel_werden_gefunden(repo, schluessel):
    datei(repo, "a.md", f"hier: {schluessel}\n")
    erg = lauf(repo, "unverfaenglich")
    assert erg.returncode == 1, erg.stdout
    assert "SECRET" in erg.stdout
    assert schluessel not in erg.stdout


def test_kurzes_sk_ist_kein_schluessel(repo):
    datei(repo, "a.md", "Das Wort task-force und sk-kurz sind harmlos.\n")
    assert lauf(repo, "unverfaenglich").returncode == 0


def test_neue_datei_ohne_git_add_wird_geprueft(repo):
    datei(repo, "neu.md", "enthält kunde.example\n")
    assert lauf(repo, "kunde.example").returncode == 1


def test_ignorierte_datei_wird_nicht_geprueft(repo):
    datei(repo, ".gitignore", "lokal.txt\n")
    datei(repo, "lokal.txt", "kunde.example\n")
    assert lauf(repo, "kunde.example").returncode == 0


def test_liste_aus_datei_mit_kommentar_leerzeile_und_crlf(repo, tmp_path):
    liste = tmp_path / "liste.txt"
    liste.write_bytes(b"# Kommentar\r\n\r\nerster.begriff\r\nzweiter-begriff\r\n")
    datei(repo, "a.md", "hier steht zweiter-begriff\n")
    erg = lauf(repo, "-f", str(liste))
    assert erg.returncode == 1
    assert "Nr. 2" in erg.stdout
    assert "2 Begriff(e)" not in erg.stdout  # Treffer, also kein "sauber"-Satz


def test_liste_aus_scrub_terms_im_arbeitsverzeichnis(repo):
    (repo / ".scrub-terms").write_text("# x\nlokaler.begriff\n", encoding="utf-8")
    datei(repo, ".gitignore", ".scrub-terms\n")
    datei(repo, "a.md", "mit lokaler.begriff darin\n")
    assert lauf(repo).returncode == 1


def test_ohne_begriffe_exit_2(repo):
    datei(repo, "a.md", "x\n")
    assert lauf(repo).returncode == 2


def test_fehlende_listendatei_exit_2(repo, tmp_path):
    assert lauf(repo, "-f", str(tmp_path / "gibt-es-nicht.txt")).returncode == 2


def test_dieses_repo_ist_mit_leerem_begriff_sauber_bei_schluesseln():
    """Der Baum selbst enthält keine Schlüsselmuster (die Tests setzen sie zur Laufzeit zusammen)."""
    erg = subprocess.run([BASH, str(SCRIPT), "unverfaeng" + "lich-xyz"], cwd=REPO, capture_output=True,
                         text=True, encoding="utf-8", timeout=120)
    assert erg.returncode == 0, erg.stdout

"""Gemeinsame Hilfen: Importpfade, Beispiel-Vault als Kopie, Hook-Aufruf als Prozess."""
from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest


def finde_bash() -> str | None:
    """Git Bash, nicht das WSL-`bash.exe` aus System32, das unter Windows zuerst auf dem PATH liegt."""
    if os.name == "nt":
        for kandidat in (r"C:\Program Files\Git\bin\bash.exe", r"C:\Program Files (x86)\Git\bin\bash.exe"):
            if Path(kandidat).exists():
                return kandidat
    return shutil.which("bash")

REPO = Path(__file__).resolve().parent.parent
PLUGIN = REPO / "plugins" / "brain-kit"
sys.path.insert(0, str(PLUGIN / "lib"))
sys.path.insert(0, str(PLUGIN / "hooks"))
sys.path.insert(0, str(PLUGIN / "engine"))
sys.path.insert(0, str(PLUGIN / "scripts"))

ENV_VARIABLEN = ("BRAIN_ROOT", "BRAIN_ROOTS", "BRAIN_KIT_CHILD", "BRAIN_SKIP_CAPTURE",
                 "BRAIN_SKIP_COMPILE", "CLAUDE_PLUGIN_DATA", "BRAIN_KIT_INDEX", "BRAIN_KIT_MCP",
                 "BRAIN_KIT_MCP_PORT", "BRAIN_KIT_MCP_LEERLAUF_S", "BRAIN_KIT_EINSPIELEN")


def lade_modul(name: str, pfad: Path):
    spec = importlib.util.spec_from_file_location(name, pfad)
    modul = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modul)
    return modul


@pytest.fixture
def check():
    return lade_modul("vault_check", REPO / "vault" / "check.py")


@pytest.fixture(autouse=True)
def saubere_umgebung(monkeypatch):
    for name in ENV_VARIABLEN:
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def vault(tmp_path) -> Path:
    """Eine Kopie des Beispiel-Vaults, die ein Test ändern darf."""
    ziel = tmp_path / "brain"
    shutil.copytree(REPO / "vault", ziel)
    return ziel


def schreibe_node(ordner: Path, slug: str, *, typ="claim", beschreibung="eine Beschreibung",
                  tags="alpha, beta, gamma, delta", datum="2026-01-01", extra="",
                  rumpf="Text.\n\nVerwandt: [[postgres]]\n") -> Path:
    ordner.mkdir(parents=True, exist_ok=True)
    pfad = ordner / f"{slug}.md"
    pfad.write_text(
        f"---\nname: {slug}\ndescription: \"{beschreibung}\"\ntype: {typ}\n"
        f"tags: [{tags}]\ndate: {datum}\n{extra}---\n\n{rumpf}", encoding="utf-8", newline="\n")
    return pfad


def starte_hook(skript: str, eingabe: dict | str, env_extra: dict | None = None,
                args: list[str] | None = None) -> subprocess.CompletedProcess:
    """Startet ein Hook-Skript wie Claude Code: JSON auf stdin, Umgebung ohne BRAIN_*."""
    env = {k: v for k, v in os.environ.items() if k not in ENV_VARIABLEN}
    env.update(env_extra or {})
    # ensure_ascii=False: echte UTF-8-Bytes auf stdin, wie Claude Code sie liefert; sonst bliebe der
    # Dekodierpfad von `lies_hook_eingabe` ungetestet.
    roh = eingabe if isinstance(eingabe, str) else json.dumps(eingabe, ensure_ascii=False)
    return subprocess.run(
        [sys.executable, str(PLUGIN / "hooks" / skript), *(args or [])],
        input=roh.encode("utf-8"), capture_output=True, env=env, timeout=60)


def kontext_aus(ergebnis: subprocess.CompletedProcess) -> str:
    """additionalContext aus der Hook-Ausgabe, leer wenn der Hook schwieg."""
    ausgabe = ergebnis.stdout.decode("utf-8").strip()
    if not ausgabe:
        return ""
    return json.loads(ausgabe)["hookSpecificOutput"]["additionalContext"]

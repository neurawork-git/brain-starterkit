"""Wurzeln, Zustandsordner und Hilfen, die alle Hooks teilen.

`BRAIN_ROOT` ist Pflicht und hat bewusst keinen Standardwert: Ein geratener Pfad
schickt Mitschriften in den Plugin-Cache, wo sie beim nächsten Update verschwinden.
Ohne die Variable tun die Hooks nichts.

`BRAIN_ROOTS` (optional) nennt zusätzliche Wurzeln, nur zum Lesen, getrennt mit `;`
(unter macOS/Linux auch `:`). Geschrieben wird ausschließlich nach `BRAIN_ROOT`.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import time
from datetime import datetime
from pathlib import Path

# Die Kindprozesse (`claude -p`) tragen diese Variable; ihre Hooks beenden sich sofort,
# sonst startet der Compile einen Compile.
KIND_VARIABLE = "BRAIN_KIT_CHILD"


def ist_kindprozess() -> bool:
    return bool(os.environ.get(KIND_VARIABLE))


def _pfad(roh: str) -> Path:
    return Path(os.path.expanduser(roh.strip())).resolve()


def brain_root() -> Path | None:
    """Die eigene, beschreibbare Wurzel. None, wenn nicht gesetzt oder kein Ordner."""
    roh = os.environ.get("BRAIN_ROOT", "").strip()
    if not roh:
        return None
    pfad = _pfad(roh)
    return pfad if pfad.is_dir() else None


def zusatz_wurzeln() -> list[Path]:
    """Weitere Wurzeln aus BRAIN_ROOTS, nur lesend. Fehlende Ordner entfallen still."""
    roh = os.environ.get("BRAIN_ROOTS", "").strip()
    if not roh:
        return []
    trenner = r"[;]" if sys.platform == "win32" else r"[;:]"
    eigene = brain_root()
    ergebnis: list[Path] = []
    for teil in re.split(trenner, roh):
        if not teil.strip():
            continue
        pfad = _pfad(teil)
        if pfad.is_dir() and pfad != eigene and pfad not in ergebnis:
            ergebnis.append(pfad)
    return ergebnis


def alle_wurzeln() -> list[Path]:
    """Eigene Wurzel zuerst, dann die zusätzlichen. Leer ohne BRAIN_ROOT."""
    eigene = brain_root()
    return [eigene, *zusatz_wurzeln()] if eigene else []


def zustandsordner(root: Path, anlegen: bool = True) -> Path:
    """Laufzeitzustand (Sperren, Logs, Stand der Verdichtung): immer `<root>/.state/`.

    Bewusst NICHT `CLAUDE_PLUGIN_DATA`: Diese Variable gilt nur in Hook-Prozessen, nicht im
    Terminal und nicht im Bash-Werkzeug. Der Zustand läge dann je nach Aufrufer an zwei
    Orten, und ein von Hand gestarteter `compile.py` hielte alle schon verdichteten Logs
    für offen. Außerdem ist der Plugin-Datenordner einer je Plugin, nicht je Brain.
    `.state/` steht in `vault/.gitignore`.
    """
    pfad = root / ".state"
    if anlegen:
        pfad.mkdir(parents=True, exist_ok=True)
    return pfad


# Claude Code lädt von der Indexdatei MEMORY.md nur den Anfang: die ersten 200 Zeilen oder
# 25 KB, je nachdem, was zuerst erreicht ist. Quelle: https://code.claude.com/docs/en/memory
# 25 KB rechnen wir als 25 * 1024 Byte.
MEMORY_MAX_ZEILEN = 200
MEMORY_MAX_BYTES = 25 * 1024


def memory_befund(root: Path) -> str:
    """Meldung, wenn `MEMORY.md` über der geladenen Grenze liegt, sonst leer."""
    datei = root / "MEMORY.md"
    try:
        daten = datei.read_bytes()
    except OSError:
        return ""
    zeilen = daten.count(b"\n") + (1 if daten and not daten.endswith(b"\n") else 0)
    grund = []
    if zeilen > MEMORY_MAX_ZEILEN:
        grund.append(f"{zeilen} Zeilen (Grenze {MEMORY_MAX_ZEILEN})")
    if len(daten) > MEMORY_MAX_BYTES:
        grund.append(f"{len(daten) / 1024:.1f} KB (Grenze {MEMORY_MAX_BYTES // 1024} KB)")
    if not grund:
        return ""
    return ("MEMORY.md ist zu lang: " + ", ".join(grund) + ". Claude Code lädt nur den Anfang "
            "dieser Datei, der Rest fehlt still (https://code.claude.com/docs/en/memory). "
            "Lagere Sektionen nach topics/<thema>/INDEX.md aus.")


# --- Sperre (atomar) ---------------------------------------------------------------------

def nimm_sperre(pfad: Path, max_alter_s: float) -> bool:
    """Legt die Sperrdatei atomar an. False, wenn eine frische Sperre existiert.

    Eine Sperre, die länger als `max_alter_s` nicht aufgefrischt wurde, gilt als Rest eines
    abgestürzten Laufs und wird übernommen. Prüfen und Anlegen sind ein Schritt
    (`O_EXCL`): zwei gleichzeitige Sitzungsstarts können nicht beide gewinnen.
    """
    for _ in range(2):
        try:
            fd = os.open(pfad, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            try:
                if time.time() - pfad.stat().st_mtime < max_alter_s:
                    return False
                pfad.unlink()
            except FileNotFoundError:
                pass
            except OSError:
                return False
            continue
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(json.dumps({"pid": os.getpid(), "ts": time.time()}))
        return True
    return False


def frische_sperre(pfad: Path, max_alter_s: float) -> bool:
    try:
        return time.time() - pfad.stat().st_mtime < max_alter_s
    except OSError:
        return False


def sperre_auffrischen(pfad: Path) -> None:
    try:
        os.utime(pfad)
    except OSError:
        pass


def gib_sperre_frei(pfad: Path) -> None:
    try:
        pfad.unlink()
    except OSError:
        pass


# --- Verdichtungsmodus ---------------------------------------------------------------------

MODUS_VARIABLE = "BRAIN_KIT_VERDICHTEN"
MODI = ("direkt", "pruefen")


def verdichtungsmodus() -> str:
    """`direkt` (Standard): der Lauf schreibt Nodes in den Graphen. `pruefen`: er schreibt
    Vorschläge nach `_vorschlaege/`, die ein Mensch mit `/review` annimmt oder verwirft.
    Ein anderer Wert ist ein Fehler, kein Anlass zu raten."""
    roh = os.environ.get(MODUS_VARIABLE, "").strip().lower() or "direkt"
    if roh not in MODI:
        raise ValueError(f"{MODUS_VARIABLE}={roh!r}: erlaubt sind {' oder '.join(MODI)}")
    return roh


def mcp_an() -> bool:
    """`BRAIN_KIT_MCP=an` (auch 1, ja, on, true): Der SessionStart-Hook startet den gemeinsamen lokalen
    MCP-Dienst, falls er nicht läuft. Ohne diesen Eintrag startet ihn nur, wer `brain_mcp.py start`
    ruft: Ein Hook soll keinen dauerhaften Prozess ungefragt starten."""
    return os.environ.get("BRAIN_KIT_MCP", "").strip().lower() in ("an", "1", "ja", "on", "true")


def einspielen_an() -> bool:
    """`BRAIN_KIT_EINSPIELEN=aus` (auch 0, nein, off, false) schaltet das Einspielen vor jedem Prompt
    ab: der `UserPromptSubmit`-Hook tut dann nichts. Erfassen und Verdichten bleiben unberührt."""
    return os.environ.get("BRAIN_KIT_EINSPIELEN", "").strip().lower() not in ("aus", "0", "nein", "off", "false")


def heute() -> str:
    return datetime.now().astimezone().strftime("%Y-%m-%d")


_TAGESLOG = re.compile(r"^\d{4}-\d{2}-\d{2}\.md$")


def offene_logs(root: Path, stand_datei: Path, heute: str, mit_heute: bool = False) -> list[Path]:
    """Tageslogs ohne das heutige, deren Hash nicht im Stand der Verdichtung steht.

    Das heutige Log bleibt ausgenommen, weil noch daran angehängt wird (`mit_heute=True`
    nimmt es mit, für den Handaufruf). `compile-log.md` und alles, was kein Datumsname ist,
    zählt nicht.
    """
    ordner = root / ".daily"
    if not ordner.is_dir():
        return []
    try:
        bekannt = lade_stand(stand_datei).get("ingested", {})
    except AttributeError:
        bekannt = {}
    offen = []
    for pfad in sorted(ordner.glob("*.md")):
        if not _TAGESLOG.match(pfad.name) or (pfad.name == f"{heute}.md" and not mit_heute):
            continue
        try:
            aktuell = datei_hash(pfad)
        except OSError:
            continue
        if bekannt.get(pfad.name, {}).get("hash") != aktuell:
            offen.append(pfad)
    return offen


def datei_hash(pfad: Path) -> str:
    return hashlib.sha256(pfad.read_bytes()).hexdigest()[:16]


def lade_stand(datei: Path) -> dict:
    try:
        daten = json.loads(datei.read_text(encoding="utf-8"))
        return daten if isinstance(daten, dict) else {"ingested": {}}
    except (OSError, json.JSONDecodeError):
        return {"ingested": {}}


def speichere_stand(datei: Path, stand: dict) -> None:
    tmp = datei.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(stand, indent=2), encoding="utf-8")
    os.replace(tmp, datei)


def markiere_verdichtet(stand_datei: Path, log: Path) -> None:
    """Trägt das Log mit seinem aktuellen Hash in den Stand ein. Die EINE Buchführung:
    der Auslöser, `compile.py` und `/consolidate` (über `engine/markiere.py`) lesen und
    schreiben dieselbe Datei. Der Stand wird dabei frisch gelesen, damit ein parallel
    eingetragenes Log nicht überschrieben wird."""
    stand = lade_stand(stand_datei)
    stand.setdefault("ingested", {})[log.name] = {
        "hash": datei_hash(log),
        "compiled_at": datetime.now().astimezone().isoformat(timespec="seconds"),
    }
    speichere_stand(stand_datei, stand)


def logge(root: Path, marke: str, text: str) -> None:
    """Eine Zeile nach <Zustand>/flush.log. Darf nie scheitern."""
    try:
        zeit = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with (zustandsordner(root) / "flush.log").open("a", encoding="utf-8") as f:
            f.write(f"{zeit} [{marke}] {text}\n")
    except Exception:
        pass


def lies_hook_eingabe() -> dict:
    """JSON von stdin. Unter Windows kommen Pfade mitunter mit unmaskierten
    Rückwärtsschrägstrichen; dann einmal reparieren und neu lesen."""
    # Als Bytes lesen und selbst als UTF-8 deuten: unter Windows nähme `sys.stdin.read()`
    # die Systemcodepage und machte aus jedem Umlaut im Prompt Unsinn.
    roh = sys.stdin.buffer.read().decode("utf-8", errors="replace")
    try:
        daten = json.loads(roh)
    except json.JSONDecodeError:
        daten = json.loads(re.sub(r'(?<!\\)\\(?!["\\])', r"\\\\", roh))
    return daten if isinstance(daten, dict) else {}

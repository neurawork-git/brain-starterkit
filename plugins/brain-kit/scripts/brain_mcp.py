"""Steuert den gemeinsamen lokalen MCP-Dienst (`mcp/server.py`): ein Prozess für alle Sitzungen.

    python brain_mcp.py start            # startet den Dienst losgelöst, wenn er nicht schon läuft
    python brain_mcp.py stop             # beendet ihn (prüft vorher, dass die PID unser Dienst ist)
    python brain_mcp.py status           # läuft er, auf welchem Port, seit wann
    python brain_mcp.py config           # gibt den `claude mcp add-json`-Befehl aus (ohne Token)
    python brain_mcp.py config --mit-token   # Variante mit `--header` (Token landet in ~/.claude.json)
    python brain_mcp.py header           # JSON mit dem Authorization-Header (für headersHelper)
    python brain_mcp.py token-neu        # erneuert das Token, gilt sofort

Optionen: `--root <BRAIN_ROOT>` (sonst die Umgebungsvariable), `--port <n>` (Standard 47831 oder
`BRAIN_KIT_MCP_PORT`), `--leerlauf <Sekunden>` (Standard 8 Stunden, danach beendet sich der Dienst).

Ein zweiter `start` erkennt den laufenden Dienst und tut nichts. Der SessionStart-Hook startet
den Dienst nur, wenn in `env` `BRAIN_KIT_MCP=an` steht (Opt-in): Ein Hook soll keinen dauerhaften
Prozess ungefragt starten.
"""
from __future__ import annotations

import http.client
import json
import os
import subprocess
import sys
import time
from pathlib import Path

PLUGIN = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PLUGIN / "lib"))

import kitconfig  # noqa: E402

SERVER = PLUGIN / "mcp" / "server.py"
DEFAULT_PORT = 47831
NAME = "brain"


def _modul():
    import importlib.util
    spec = importlib.util.spec_from_file_location("brain_mcp_server", SERVER)
    m = importlib.util.module_from_spec(spec)
    sys.modules["brain_mcp_server"] = m
    spec.loader.exec_module(m)
    return m


def lies_zahl(pfad: Path) -> int | None:
    try:
        return int(pfad.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return None


def frage(root: Path, port: int, methode: str = "ping",
          anonym_ok: bool = False) -> tuple[int | None, dict | None, str | None]:
    """Fragt den Dienst auf `port` mit dem Token. (HTTP-Status, Antwort, PID aus dem Antwortkopf).
    `anonym_ok`: fehlt das Token, wird trotzdem gefragt (der Dienst antwortet 401, nennt aber seine PID)."""
    m = _modul()
    token = m.lies_token(root)
    if not token and not anonym_ok:
        return None, None, None
    try:
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
        c.request("POST", "/mcp", body=json.dumps({"jsonrpc": "2.0", "id": 1, "method": methode, "params": {}}),
                  headers={"Content-Type": "application/json", **({"Authorization": f"Bearer {token}"} if token else {}),
                           "Host": f"127.0.0.1:{port}", "MCP-Protocol-Version": "2025-11-25"})
        r = c.getresponse()
        daten = r.read()
        pid = r.getheader("X-Brain-Kit-Pid")
        c.close()
        return r.status, json.loads(daten) if daten else None, pid
    except (OSError, http.client.HTTPException, ValueError):
        return None, None, None


def laeuft(root: Path, port_suche: int | None = None, schreibe: bool = True) -> tuple[int, int] | None:
    """(PID, Port), wenn unser Dienst unter dem vermerkten Port antwortet und die PID zum Vermerk passt.

    Fehlen die Vermerke (z. B. `.state/` gelöscht), wird mit `port_suche` der erwartete Port befragt:
    Antwortet dort unser Dienst mit dem (nötigenfalls neu angelegten) Token, wird er übernommen und die
    Vermerke werden neu geschrieben. Der Dienst liest das Token bei jeder Anfrage aus der Datei, ein fremder
    Prozess kennt es nicht. Mit `schreibe=False` (so fragt `status`) wird nichts angelegt oder geschrieben:
    kein Token, kein `.state/`, keine Vermerke; ohne Vermerke und ohne Token gilt der Dienst als nicht erkannt."""
    m = _modul()
    pid, port = lies_zahl(m.pid_datei(root, schreibe)), lies_zahl(m.port_datei(root, schreibe))
    if not schreibe:
        return _laeuft_lesend(root, pid, port, port_suche)
    if pid is None or port is None:
        if port_suche is None:
            return None
        if schreibe:
            m.lege_token_an(root)
        status, antwort, antwort_pid = frage(root, port_suche)
        if status == 200 and isinstance(antwort, dict) and "result" in antwort \
                and antwort_pid and antwort_pid.isdigit():
            if schreibe:
                m.pid_datei(root).write_text(antwort_pid, encoding="utf-8")
                m.port_datei(root).write_text(str(port_suche), encoding="utf-8")
            return int(antwort_pid), port_suche
        return None
    status, _, antwort_pid = frage(root, port)
    if status == 200 and antwort_pid == str(pid):
        return pid, port
    return None


def _laeuft_lesend(root: Path, pid: int | None, port: int | None, port_suche: int | None) -> tuple[int, int] | None:
    """Wie `laeuft`, ohne etwas zu schreiben. Auch ohne Token erkennbar: Unser Dienst antwortet 401 und
    nennt dabei seine PID; ein fremder Prozess auf dem Port tut das nicht."""
    ziel = port if port is not None else port_suche
    if ziel is None:
        return None
    status, antwort, antwort_pid = frage(root, ziel, anonym_ok=True)
    if not (antwort_pid and antwort_pid.isdigit()):
        return None
    if status == 401 or (status == 200 and isinstance(antwort, dict) and "result" in antwort):
        if pid is not None and port is not None and antwort_pid != str(pid):
            return None
        return int(antwort_pid), ziel
    return None


def url(port: int) -> str:
    return f"http://127.0.0.1:{port}/mcp"


def start(root: Path, port: int, leerlauf: str | None) -> int:
    m = _modul()
    lege_an = m.lege_token_an(root)
    bestehend = laeuft(root, port)
    if bestehend:
        print(f"Läuft bereits (PID {bestehend[0]}, {url(bestehend[1])}). Nichts getan.")
        return 0
    # Reste eines beendeten Dienstes entfernen (nur Vermerke, kein Prozess wird angefasst)
    m.pid_datei(root).unlink(missing_ok=True)
    m.port_datei(root).unlink(missing_ok=True)
    befehl = [sys.executable, str(SERVER), "--root", str(root), "--port", str(port)]
    if leerlauf:
        befehl += ["--leerlauf", leerlauf]
    kwargs: dict = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW
    else:
        kwargs["start_new_session"] = True
    subprocess.Popen(befehl, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     env={**os.environ, "BRAIN_ROOT": str(root)}, **kwargs)
    ende = time.time() + 10
    while time.time() < ende:
        a = laeuft(root)
        if a:
            print(f"Gestartet (PID {a[0]}, {url(a[1])}). Token: {lege_an}")
            return 0
        time.sleep(0.2)
    log = m.kitconfig.zustandsordner(root) / "mcp.log"
    letzte = log.read_text(encoding="utf-8", errors="replace").splitlines()[-3:] if log.is_file() else []
    # Ein zweiter Start gegen einen laufenden Dienst scheitert am Port: das ist kein Fehler.
    a = laeuft(root)
    if a:
        print(f"Läuft bereits (PID {a[0]}, {url(a[1])}).")
        return 0
    print(f"Dienst antwortet nicht auf Port {port}. Port belegt? Letzte Logzeilen: {letzte}")
    return 1


def stop(root: Path, port_suche: int | None = None) -> int:
    m = _modul()
    laeuft(root, port_suche)  # übernimmt einen Dienst ohne Vermerke, damit er sich beenden lässt
    pid, port = lies_zahl(m.pid_datei(root)), lies_zahl(m.port_datei(root))
    if pid is None:
        print("Läuft nicht (kein PID-Vermerk).")
        return 0
    if laeuft(root) is None:
        # Antwortet nicht: Vermerk ist ein Rest. Einen fremden Prozess mit dieser PID rühren wir nie an.
        m.pid_datei(root).unlink(missing_ok=True)
        m.port_datei(root).unlink(missing_ok=True)
        print(f"Kein Dienst unter PID {pid}, Vermerke entfernt (der Prozess wurde nicht angefasst).")
        return 0
    try:
        if sys.platform == "win32":
            subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, timeout=15,
                           creationflags=subprocess.CREATE_NO_WINDOW)
        else:
            import signal
            os.kill(pid, signal.SIGTERM)
    except (OSError, subprocess.SubprocessError) as e:
        print(f"Beenden gescheitert: {e}")
        return 1
    for _ in range(50):
        if laeuft(root) is None:
            m.pid_datei(root).unlink(missing_ok=True)
            m.port_datei(root).unlink(missing_ok=True)
            print(f"Beendet (PID {pid}).")
            return 0
        time.sleep(0.1)
    print(f"PID {pid} läuft noch.")
    return 1


def status(root: Path, port_suche: int | None = None) -> int:
    """Liest nur. Vermerke und Token erneuern allein `start` und `stop`."""
    a = laeuft(root, port_suche, schreibe=False)
    m = _modul()
    tok = m.token_datei(root, anlegen=False)
    if not a:
        print("Läuft nicht." + ("" if tok.is_file() else " (Noch kein Token: `start` legt es an.)"))
        return 1
    print(f"Läuft: PID {a[0]}, {url(a[1])}")
    print(f"  Datei mit dem Zugangstoken: {tok}")
    print(f"  Log: {tok.parent / 'mcp.log'}")
    return 0


def befehl_config(root: Path, port: int, zeige_geheimnis: bool) -> int:
    m = _modul()
    python = Path(sys.executable).as_posix()
    skript = Path(__file__).resolve().as_posix()
    if zeige_geheimnis:
        token = m.lies_token(root)
        if not token:
            print("Kein Token vorhanden, erst `start` aufrufen.")
            return 1
        print("# Achtung: Das Token steht danach im Klartext in ~/.claude.json und in dieser Ausgabe.\n"
              f'claude mcp add --transport http --scope local {NAME} {url(port)} --header "Authorization: Bearer {token}"')
        return 0
    helfer = f'"{python}" "{skript}" header --root "{Path(root).as_posix()}"'
    eintrag = json.dumps({"type": "http", "url": url(port), "headersHelper": helfer}, ensure_ascii=False)
    print("# Im Projekt, in dem du das Brain nutzen willst (Bash/Git-Bash). `--scope local` = nur dieses\n"
          "# Projekt, nur für dich; das Token steht nicht in der Konfiguration, ein Helfer liest es bei jeder\n"
          "# Verbindung aus der Datei.\n"
          f"claude mcp add-json --scope local {NAME} '{eintrag.replace(chr(39), chr(39) + chr(92) + chr(39) + chr(39))}'")
    return 0


def befehl_header(root: Path) -> int:
    token = _modul().lies_token(root)
    if not token:
        print("kein Token (erst `brain_mcp.py start`)", file=sys.stderr)
        return 1
    print(json.dumps({"Authorization": f"Bearer {token}"}))
    return 0


def main(argv: list[str]) -> int:
    args = list(argv)

    def opt(name: str, standard: str | None = None) -> str | None:
        if name in args:
            i = args.index(name)
            wert = args[i + 1] if i + 1 < len(args) else ""
            del args[i:i + 2]
            return wert
        return standard

    root_arg = opt("--root")
    port = int(opt("--port", os.environ.get("BRAIN_KIT_MCP_PORT") or DEFAULT_PORT) or DEFAULT_PORT)
    leerlauf = opt("--leerlauf")
    zeige_geheimnis = "--mit-token" in args
    args = [a for a in args if a != "--mit-token"]
    if root_arg:
        os.environ["BRAIN_ROOT"] = root_arg
    if len(args) != 1 or args[0] not in ("start", "stop", "status", "config", "header", "token-neu"):
        print(__doc__)
        return 2
    root = kitconfig.brain_root()
    if root is None:
        print("BRAIN_ROOT ist nicht gesetzt oder kein Ordner (oder --root zeigt ins Leere).", file=sys.stderr)
        return 2
    befehl = args[0]
    if befehl == "start":
        return start(root, port, leerlauf)
    if befehl == "stop":
        return stop(root, port)
    if befehl == "status":
        return status(root, port)
    if befehl == "config":
        return befehl_config(root, port, zeige_geheimnis)
    if befehl == "header":
        return befehl_header(root)
    _modul().lege_token_an(root, erneuern=True)
    print("Token erneuert. Der laufende Dienst nimmt nur noch das neue; Clients mit `headersHelper` holen es "
          "bei der nächsten Verbindung selbst.")
    return 0


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    raise SystemExit(main(sys.argv[1:]))

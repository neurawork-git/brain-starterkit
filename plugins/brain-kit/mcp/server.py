"""EIN gemeinsamer, lokaler MCP-Dienst über das Brain: nur lesend, nur Standardbibliothek.

    python server.py [--root <BRAIN_ROOT>] [--port 47831] [--leerlauf <Sekunden>]

Gestartet und beendet wird er über `scripts/brain_mcp.py start|stop|status`. Es gibt keinen
stdio-Server und keinen Prozess je Sitzung: Ein Dienst bedient alle Sitzungen und alle
Werkzeuge, die MCP über HTTP sprechen.

Transport: Streamable HTTP, ein Endpunkt, `POST /mcp`, JSON-RPC 2.0, Antwort immer als
`application/json` (nie als Stream). Gelesen wurde die Fassung 2026-07-28 der Spezifikation
(zustandslos: kein `initialize`, kein `Mcp-Session-Id`, jede Anfrage trägt Version und Fähigkeiten
in `_meta`, `server/discover`). Zusätzlich bedient der Dienst Clients der Fassungen 2025-03-26
bis 2025-11-25 mit `initialize`-Handshake (ohne Sitzungs-ID, das ist erlaubt) und `ping`.
Ein Client ohne Handshake und ohne Versionsangabe wird wie ein zustandsloser behandelt.

Werkzeuge (alle nur lesend): brain_search, brain_get, brain_neighbors, brain_recent, brain_due,
brain_stats. Es gibt kein Schreibwerkzeug.

Sicherheit:
  - bindet nur an 127.0.0.1,
  - prüft `Host` und `Origin` (DNS-Rebinding): ein fremder Origin oder Host bekommt 403,
  - verlangt `Authorization: Bearer <Token>`, das Token steht in `$BRAIN_ROOT/.state/mcp-token`
    (nur für den Nutzer lesbar, soweit das System es erlaubt) und wird bei jeder Anfrage frisch
    gelesen, ein erneuertes Token gilt also sofort,
  - begrenzt die Größe von Anfrage und Antwort,
  - löst Pfade nie aus einem Slug auf: ein Slug ist ein Schlüssel in den Graphen, und gelesen wird
    nur, was nach `resolve()` unterhalb einer konfigurierten Wurzel liegt.

Er beendet sich nach einstellbarer Leerlaufzeit (Standard 8 Stunden) selbst und schreibt PID und
Port nach `$BRAIN_ROOT/.state/mcp.pid` und `mcp.port`.
"""
from __future__ import annotations

import contextlib
import hmac
import json
import os
import re
import secrets
import signal
import socket
import socketserver
import sqlite3
import subprocess
import sys
import threading
import time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

PLUGIN = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PLUGIN / "lib"))

import kitconfig  # noqa: E402
from brain_graph import BrainGraph, Node, heute_iso, norm  # noqa: E402
from index import BrainIndex, IndexFehler, IndexGraph, index_aus  # noqa: E402

NAME = "brain-kit"
VERSION = "1.2.2"
SUPPORTED = ("2026-07-28", "2025-11-25", "2025-06-18", "2025-03-26")
MODERN = "2026-07-28"
LEGACY_INIT = ("2025-11-25", "2025-06-18", "2025-03-26")
META_VERSION = "io.modelcontextprotocol/protocolVersion"
META_SERVER = "io.modelcontextprotocol/serverInfo"

DEFAULT_PORT = 47831
DEFAULT_LEERLAUF_S = 8 * 3600
MAX_BODY = 64 * 1024
MAX_ANTWORT = 24_000           # Zeichen je Werkzeugantwort
MAX_GET = 20_000               # Zeichen Dateitext bei brain_get
MAX_NACHBARN = 40
SOCKET_TIMEOUT_S = 15

ERR_PARSE, ERR_REQUEST, ERR_METHOD, ERR_PARAMS, ERR_INTERN = -32700, -32600, -32601, -32602, -32603
ERR_HEADER_MISMATCH, ERR_VERSION = -32020, -32022

INSTRUCTIONS = ("Nur lesender Zugriff auf ein Brain aus Markdown-Nodes. brain_search zuerst, dann brain_get "
                "für den Volltext eines Treffers; brain_neighbors folgt den [[Kanten]]. Als UNGÜLTIG "
                "gekennzeichnete Nodes sind abgelaufen, abgelöst oder noch nicht gültig.")

TOOLS: list[dict[str, Any]] = [
    {"name": "brain_search",
     "description": "Sucht im Brain (Titel, Slug, Tags, Beschreibung, Text) und liefert die besten Nodes als "
                    "Einzeiler. Ungültige Nodes stehen hinter den gültigen und sind gekennzeichnet.",
     "inputSchema": {"type": "object", "properties": {
         "query": {"type": "string", "description": "Suchtext, Stichwörter oder ein ganzer Satz"},
         "limit": {"type": "integer", "minimum": 1, "maximum": 20, "default": 5}}, "required": ["query"]}},
    {"name": "brain_get",
     "description": "Liefert den Volltext eines Nodes (mit Kopf) zum Slug, gekürzt bei 20000 Zeichen.",
     "inputSchema": {"type": "object", "properties": {
         "slug": {"type": "string", "description": "Dateiname ohne .md, wie ihn brain_search nennt"}},
         "required": ["slug"]}},
    {"name": "brain_neighbors",
     "description": "Nodes, die ein Node verlinkt (und die auf ihn verlinken), bis Tiefe 2.",
     "inputSchema": {"type": "object", "properties": {
         "slug": {"type": "string"},
         "depth": {"type": "integer", "minimum": 1, "maximum": 2, "default": 1}}, "required": ["slug"]}},
    {"name": "brain_recent",
     "description": "Die zuletzt geänderten Nodes (Änderungszeit der Datei).",
     "inputSchema": {"type": "object", "properties": {
         "limit": {"type": "integer", "minimum": 1, "maximum": 50, "default": 10}}}},
    {"name": "brain_due",
     "description": "Fällige Wiedervorlagen: Nodes mit review_after heute oder früher, dazu abgelaufene "
                    "(invalid_at).",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "brain_stats",
     "description": "Kennzahlen: Zahl der Nodes je Typ, Kanten, Ungültiges, Fälliges, Wurzeln, Suchweg.",
     "inputSchema": {"type": "object", "properties": {}}},
]
for _t in TOOLS:
    _t["annotations"] = {"title": _t["name"], "readOnlyHint": True, "destructiveHint": False,
                         "idempotentHint": True, "openWorldHint": False}


class ToolFehler(Exception):
    """Fehler bei der Ausführung eines Werkzeugs: geht als Ergebnis mit isError zurück, nicht als JSON-RPC-Fehler."""


# --- Token ----------------------------------------------------------------------------------------

def token_datei(root: Path, anlegen: bool = True) -> Path:
    return kitconfig.zustandsordner(root, anlegen) / "mcp-token"


def beschraenke_zugriff(pfad: Path) -> bool:
    """Datei nur für den Nutzer lesbar, soweit das System es erlaubt. True, wenn es gelang."""
    try:
        if os.name == "nt":
            nutzer = os.environ.get("USERNAME", "")
            if not nutzer:
                return False
            r = subprocess.run(["icacls", str(pfad), "/inheritance:r", "/grant:r", f"{nutzer}:F"],
                               capture_output=True, timeout=15, creationflags=subprocess.CREATE_NO_WINDOW)
            return r.returncode == 0
        os.chmod(pfad, 0o600)
        return True
    except (OSError, subprocess.SubprocessError):
        return False


def lege_token_an(root: Path, erneuern: bool = False) -> Path:
    """Legt das Token an, wenn es fehlt (oder mit `erneuern` neu). Gibt den Pfad zurück."""
    pfad = token_datei(root)
    if pfad.is_file() and not erneuern:
        return pfad
    tmp = pfad.with_name(pfad.name + ".neu")
    tmp.unlink(missing_ok=True)
    fd = os.open(tmp, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(fd, "w", encoding="ascii") as f:
        f.write(secrets.token_urlsafe(32))
    beschraenke_zugriff(tmp)
    os.replace(tmp, pfad)
    return pfad


def lies_token(root: Path) -> str:
    try:
        return token_datei(root, anlegen=False).read_text(encoding="ascii").strip()
    except OSError:
        return ""


# --- Datenquelle ------------------------------------------------------------------------------------

class Quelle:
    """Der Graph für eine Anfrage: der Index, wenn es einen frischen gibt, sonst die Dateisuche
    (im Speicher gehalten und neu gelesen, sobald sich eine Datei geändert hat)."""

    def __init__(self, wurzeln: list[Path], ttl_s: float = 2.0):
        self.wurzeln = wurzeln
        self.ttl_s = ttl_s  # höchstens alle ttl_s Sekunden nach geänderten Dateien sehen
        self._lock = threading.Lock()
        self._graph: BrainGraph | None = None
        self._sig: int | None = None
        self._geprueft = 0.0

    def _datei_graph(self) -> BrainGraph:
        with self._lock:
            jetzt = time.monotonic()
            if self._graph is None or jetzt - self._geprueft >= self.ttl_s:
                sig = hash(tuple(sorted(BrainIndex(self.wurzeln).scanne().items())))
                if self._graph is None or sig != self._sig:
                    self._graph, self._sig = BrainGraph(self.wurzeln), sig
                self._geprueft = jetzt
            return self._graph

    @contextlib.contextmanager
    def graph(self):
        g = None
        if not index_aus():
            idx = BrainIndex(self.wurzeln)
            if idx.datei.is_file():
                try:
                    erg = idx.aktualisiere(frist_s=2.0, busy_ms=800)
                    if erg["vollstaendig"]:
                        g = IndexGraph(idx, idx.verbinde(busy_ms=800))
                except (IndexFehler, sqlite3.Error, OSError, ValueError):
                    g = None
        if g is not None:
            try:
                yield g, "index"
            finally:
                g.close()
        else:
            yield self._datei_graph(), "dateien"


# --- Werkzeuge ---------------------------------------------------------------------------------------

_SLUG = re.compile(r"^[\w.\- ]{1,200}$")


def _int(args: dict, name: str, default: int, lo: int, hi: int, klemmen: bool = True) -> int:
    wert = args.get(name, default)
    if isinstance(wert, bool) or not isinstance(wert, int):
        raise ToolFehler(f"{name} muss eine ganze Zahl sein")
    if klemmen:
        return max(lo, min(hi, wert))
    if not lo <= wert <= hi:
        raise ToolFehler(f"{name} muss zwischen {lo} und {hi} liegen")
    return wert


def _slug(args: dict) -> str:
    wert = args.get("slug")
    if not isinstance(wert, str) or not _SLUG.match(wert) or ".." in wert:
        raise ToolFehler("ungültiger slug: erlaubt sind Buchstaben, Ziffern, Punkt, Bindestrich, Unterstrich "
                         "und Leerzeichen (der Dateiname ohne .md), kein Pfad")
    return wert


def kappe(text: str, grenze: int = MAX_ANTWORT) -> str:
    if len(text) <= grenze:
        return text
    return text[:grenze].rstrip() + f"\n[gekürzt bei {grenze} Zeichen]"


def _beschr(n: Node, laenge: int = 160) -> str:
    d = " ".join((n.description or n.title or "").split())
    return d if len(d) <= laenge else d[:laenge - 1] + "…"


def _rel(n: Node) -> str:
    try:
        return n.path.relative_to(n.root).as_posix()
    except ValueError:
        return n.path.name


def _zeile(n: Node, heute: str) -> str:
    hinweise, _ = n.zustaende(heute)
    if n.ungueltige_felder:
        hinweise = [*hinweise, "kein Datum in " + ", ".join(n.ungueltige_felder)]
    z = f"[{n.node_type}] {n.slug} — {_beschr(n)}"
    if hinweise:
        z += f" ({'; '.join(hinweise)})"
    if not n.gueltig(heute):
        z += " [UNGÜLTIG]"
    z += f" · {_rel(n)}"
    if not n.eigene:
        z += f" · Team: {n.wurzelname()}" + (f" · {n.asserted_by}" if n.asserted_by else "")
    return z


def sichere_datei(n: Node, wurzeln: list[Path]) -> Path:
    """Der Pfad eines Nodes, nur wenn er nach `resolve()` (Symlinks aufgelöst) unter einer
    konfigurierten Wurzel liegt und eine .md-Datei ist."""
    try:
        pfad = n.path.resolve(strict=True)
    except OSError as e:
        raise ToolFehler(f"Datei nicht lesbar: {e.__class__.__name__}") from e
    erlaubt = [w.resolve() for w in wurzeln]
    if not any(_unter(pfad, w) for w in erlaubt) or pfad.suffix.lower() != ".md":
        raise ToolFehler("Pfad liegt außerhalb der konfigurierten Wurzeln")
    return pfad


def _unter(pfad: Path, wurzel: Path) -> bool:
    try:
        pfad.relative_to(wurzel)
        return True
    except ValueError:
        return False


def werkzeug_search(q: Quelle, args: dict) -> str:
    query = args.get("query")
    if not isinstance(query, str) or not query.strip() or len(query) > 1000:
        raise ToolFehler("query muss ein nicht leerer Text (höchstens 1000 Zeichen) sein")
    limit = _int(args, "limit", 5, 1, 20)
    heute = heute_iso()
    with q.graph() as (g, art):
        treffer = g.search(query, limit=limit, heute=heute)
        zeilen = [f"{i}. {_zeile(n, heute)}" for i, n in enumerate(treffer, 1)]
    kopf = f"{len(treffer)} Treffer (Suche über {'den Index' if art == 'index' else 'die Dateien'})"
    return kappe("\n".join([kopf, *zeilen]) if zeilen else kopf + ": nichts gefunden")


def _finde(g, slug: str) -> Node:
    n = g.get(slug)
    if n is None:
        raise ToolFehler(f"kein Node mit dem Slug '{slug}'")
    return n


def werkzeug_get(q: Quelle, args: dict) -> str:
    slug = _slug(args)
    heute = heute_iso()
    with q.graph() as (g, _):
        n = _finde(g, slug)
        pfad = sichere_datei(n, q.wurzeln)
        text = pfad.read_text(encoding="utf-8", errors="replace")
        kopf = [f"slug: {n.slug}", f"pfad: {_rel(n)}" + ("" if n.eigene else f" (Team: {n.wurzelname()})"),
                f"gültig: {'ja' if n.gueltig(heute) else 'NEIN (' + '; '.join(n.zustaende(heute)[0]) + ')'}"]
        if n.links:
            kopf.append("kanten: " + ", ".join(n.links[:30]))
    return kappe("\n".join(kopf) + "\n---\n" + kappe(text, MAX_GET))


def werkzeug_neighbors(q: Quelle, args: dict) -> str:
    slug = _slug(args)
    tiefe = _int(args, "depth", 1, 1, 2)
    heute = heute_iso()
    zeilen: list[str] = []
    with q.graph() as (g, _):
        start = _finde(g, slug)
        gesehen = {(start.root, start.path)}
        front = [start]
        for stufe in range(1, tiefe + 1):
            naechste: list[Node] = []
            for n in front:
                for m in g.neighbors(n, limit=20):
                    if (m.root, m.path) not in gesehen:
                        gesehen.add((m.root, m.path))
                        naechste.append(m)
            zeilen.append(f"Tiefe {stufe}: {len(naechste)} Nodes")
            for m in naechste[:max(0, MAX_NACHBARN - (len(gesehen) - 1 - len(naechste)))]:
                zeilen.append(f"  {_zeile(m, heute)}")
            front = naechste
        if hasattr(g, "eingehend"):
            ein = [m for m in g.eingehend(start.slug, limit=15) if (m.root, m.path) != (start.root, start.path)]
            zeilen.append(f"Verlinkt von: {len(ein)}")
            zeilen.extend(f"  {_zeile(m, heute)}" for m in ein)
    return kappe(f"{start.slug} — {_beschr(start, 100)}\n" + "\n".join(zeilen))


def neueste(g, limit: int) -> list[Node]:
    if hasattr(g, "neueste"):
        return g.neueste(limit)
    mit: list[tuple[float, Node]] = []
    for n in g.nodes():
        try:
            mit.append((n.path.stat().st_mtime, n))
        except OSError:
            continue
    mit.sort(key=lambda x: (-x[0], x[1].slug))
    return [n for _, n in mit[:limit]]


def werkzeug_recent(q: Quelle, args: dict) -> str:
    limit = _int(args, "limit", 10, 1, 50)
    heute = heute_iso()
    with q.graph() as (g, _):
        zeilen = []
        for n in neueste(g, limit):
            try:
                wann = datetime.fromtimestamp(n.path.stat().st_mtime).strftime("%Y-%m-%d %H:%M")
            except OSError:
                wann = "?"
            zeilen.append(f"{wann}  {_zeile(n, heute)}")
    return kappe("\n".join(zeilen) if zeilen else "Keine Nodes.")


def faellige(g, heute: str) -> list[Node]:
    if hasattr(g, "faellige"):
        return g.faellige(heute)
    return [n for n in g.nodes()
            if (n.review_after and n.review_after <= heute) or (n.invalid_at and n.invalid_at <= heute)]


def werkzeug_due(q: Quelle, args: dict) -> str:
    heute = heute_iso()
    with q.graph() as (g, _):
        liste = faellige(g, heute)
        pruefen = [n for n in liste if n.review_after and n.review_after <= heute]
        abgelaufen = [n for n in liste if n.invalid_at and n.invalid_at <= heute]
        zeilen = [f"Stichtag {heute}: {len(pruefen)} Prüfungen fällig, {len(abgelaufen)} abgelaufen"]
        zeilen += [f"Prüfung fällig seit {n.review_after}: {_zeile(n, heute)}" for n in pruefen]
        zeilen += [f"Abgelaufen seit {n.invalid_at}: {_zeile(n, heute)}" for n in abgelaufen]
    return kappe("\n".join(zeilen))


def werkzeug_stats(q: Quelle, args: dict, start: float = 0.0) -> str:
    heute = heute_iso()
    with q.graph() as (g, art):
        if hasattr(g, "statistik"):
            st = g.statistik()
        else:
            typen: dict[str, int] = {}
            kanten = abgeloest = 0
            for n in g.nodes():
                typen[n.node_type] = typen.get(n.node_type, 0) + 1
                kanten += len(n.links)
                abgeloest += bool(n.superseded_by)
            st = {"nodes": g.count(), "typen": dict(sorted(typen.items())), "kanten": kanten, "abgeloest": abgeloest}
        ungueltig = sum(1 for n in g.nodes() if not n.gueltig(heute)) if st["nodes"] <= 20000 else None
        st.update(ungueltig=ungueltig, pruefung_faellig=sum(1 for n in faellige(g, heute)
                                                            if n.review_after and n.review_after <= heute),
                  wurzeln=[w.name for w in q.wurzeln], suche="index" if art == "index" else "dateien",
                  pid=os.getpid(), laeuft_seit_s=int(time.time() - start) if start else None, version=VERSION)
    return kappe(json.dumps(st, ensure_ascii=False, indent=1))


WERKZEUGE = {"brain_search": werkzeug_search, "brain_get": werkzeug_get, "brain_neighbors": werkzeug_neighbors,
             "brain_recent": werkzeug_recent, "brain_due": werkzeug_due, "brain_stats": werkzeug_stats}


# --- Protokoll ---------------------------------------------------------------------------------------

def fehler(id_: Any, code: int, text: str, daten: Any = None) -> dict:
    e: dict[str, Any] = {"code": code, "message": text}
    if daten is not None:
        e["data"] = daten
    return {"jsonrpc": "2.0", "id": id_, "error": e}


def ergebnis(id_: Any, res: dict, modern: bool) -> dict:
    if modern:
        res = {"resultType": "complete", **res}
        res.setdefault("_meta", {})[META_SERVER] = {"name": NAME, "version": VERSION}
    return {"jsonrpc": "2.0", "id": id_, "result": res}


def bearbeite(nachricht: Any, kopf_version: str | None, quelle: Quelle, start: float) -> tuple[int, dict | None]:
    """(HTTP-Status, Antwortobjekt). Antwort None = 202 ohne Inhalt (Benachrichtigung)."""
    if not isinstance(nachricht, dict) or nachricht.get("jsonrpc") != "2.0":
        return 400, fehler(None, ERR_REQUEST, "Eine einzelne JSON-RPC-2.0-Nachricht erwartet (kein Batch)")
    methode, id_, params = nachricht.get("method"), nachricht.get("id"), nachricht.get("params", {})
    if not isinstance(methode, str):
        return 400, fehler(id_, ERR_REQUEST, "method fehlt")
    if "id" not in nachricht:
        return 202, None  # Benachrichtigung (initialized, cancelled, ...): angenommen, nichts zu tun
    if not isinstance(params, dict):
        return 400, fehler(id_, ERR_PARAMS, "params muss ein Objekt sein")
    meta = params.get("_meta") if isinstance(params.get("_meta"), dict) else {}
    meta_version = meta.get(META_VERSION)
    for v in (kopf_version, meta_version):
        if v is not None and v not in SUPPORTED:
            return 400, fehler(id_, ERR_VERSION, f"Protokollversion {v} wird nicht unterstützt",
                               {"supported": list(SUPPORTED)})
    if kopf_version and meta_version and kopf_version != meta_version:
        return 400, fehler(id_, ERR_HEADER_MISMATCH, "MCP-Protocol-Version passt nicht zu _meta")
    modern = (meta_version or kopf_version) == MODERN

    if methode == "initialize":
        gewollt = params.get("protocolVersion")
        version = gewollt if gewollt in LEGACY_INIT else LEGACY_INIT[0]
        return 200, ergebnis(id_, {"protocolVersion": version, "capabilities": {"tools": {"listChanged": False}},
                                   "serverInfo": {"name": NAME, "version": VERSION},
                                   "instructions": INSTRUCTIONS}, False)
    if methode == "ping":
        return 200, ergebnis(id_, {}, modern)
    if methode == "server/discover":
        res = {"supportedVersions": list(SUPPORTED), "capabilities": {"tools": {}}, "instructions": INSTRUCTIONS,
               "ttlMs": 3_600_000, "cacheScope": "private"}
        return 200, ergebnis(id_, res, True)
    if methode == "tools/list":
        return 200, ergebnis(id_, {"tools": TOOLS, "ttlMs": 60_000, "cacheScope": "private"} if modern
                             else {"tools": TOOLS}, modern)
    if methode == "tools/call":
        name, args = params.get("name"), params.get("arguments", {})
        if not isinstance(name, str) or name not in WERKZEUGE:
            return 200, fehler(id_, ERR_PARAMS, f"Unbekanntes Werkzeug: {str(name)[:60]}")
        if args is None:
            args = {}
        if not isinstance(args, dict):
            return 200, fehler(id_, ERR_PARAMS, "arguments muss ein Objekt sein")
        try:
            fn = WERKZEUGE[name]
            text = fn(quelle, args, start) if name == "brain_stats" else fn(quelle, args)
            res = {"content": [{"type": "text", "text": text}], "isError": False}
        except ToolFehler as e:
            res = {"content": [{"type": "text", "text": f"Fehler: {e}"}], "isError": True}
        except Exception as e:  # noqa: BLE001 - ein Werkzeugfehler darf den Dienst nicht beenden
            res = {"content": [{"type": "text", "text": f"Interner Fehler: {type(e).__name__}"}], "isError": True}
        return 200, ergebnis(id_, res, modern)
    return (404 if modern else 200), fehler(id_, ERR_METHOD, f"Methode nicht gefunden: {methode[:60]}")


# --- HTTP ------------------------------------------------------------------------------------------------

class DienstServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = os.name != "nt"  # Windows: SO_REUSEADDR erlaubte ein zweites Binden desselben Ports

    def __init__(self, port: int, root: Path, wurzeln: list[Path], leerlauf_s: float):
        self.root = root
        self.quelle = Quelle(wurzeln)
        self.leerlauf_s = leerlauf_s
        self.start = time.time()
        self.zuletzt = time.monotonic()
        super().__init__(("127.0.0.1", port), Handler)
        self.port = self.server_address[1]
        self.erlaubte_hosts = {f"127.0.0.1:{self.port}", f"localhost:{self.port}"}
        self.erlaubte_origins = {f"http://127.0.0.1:{self.port}", f"http://localhost:{self.port}"}

    def server_bind(self) -> None:
        if os.name == "nt" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        socketserver.TCPServer.server_bind(self)  # nicht HTTPServer: getfqdn kann unter Windows Sekunden dauern
        self.server_name, self.server_port = "127.0.0.1", self.server_address[1]

    def protokoll(self, text: str) -> None:
        try:
            with (kitconfig.zustandsordner(self.root) / "mcp.log").open("a", encoding="utf-8") as f:
                f.write(f"{datetime.now():%Y-%m-%d %H:%M:%S} {text}\n")
        except OSError:
            pass


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    timeout = SOCKET_TIMEOUT_S
    server: DienstServer

    def version_string(self) -> str:
        return NAME

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002 - Signatur der Basisklasse
        pass  # eigene, knappe Protokollzeilen in `_antworte`; nie Kopfzeilen oder Inhalte

    def _antworte(self, status: int, objekt: dict | None, zusatz: dict[str, str] | None = None,
                  schliessen: bool = False) -> None:
        body = b"" if objekt is None else json.dumps(objekt, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        self.send_response(status)
        if objekt is not None:
            self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Brain-Kit-Pid", str(os.getpid()))
        self.send_header("Cache-Control", "no-store")
        for k, v in (zusatz or {}).items():
            self.send_header(k, v)
        if schliessen or self.close_connection:
            self.send_header("Connection", "close")
            self.close_connection = True
        self.end_headers()
        if self.command != "HEAD" and body:
            self.wfile.write(body)
        self.server.protokoll(f"{self.command} {self.path.split('?')[0][:40]} -> {status}")

    def _verboten(self, text: str) -> None:
        self._antworte(403, fehler(None, ERR_REQUEST, text), schliessen=True)

    def _zugang_ok(self) -> bool:
        s = self.server
        if self.client_address[0] not in ("127.0.0.1", "::1"):
            self._verboten("nur lokale Verbindungen")
            return False
        if self.headers.get("Host", "").lower() not in s.erlaubte_hosts:
            self._verboten("Host nicht erlaubt")  # DNS-Rebinding: die Seite eines Fremden trägt ihren Namen im Host
            return False
        origin = self.headers.get("Origin")
        if origin is not None and origin.lower() not in s.erlaubte_origins:
            self._verboten("Origin nicht erlaubt")
            return False
        token = lies_token(s.root)
        auth = self.headers.get("Authorization", "")
        gegeben = auth[7:].strip() if auth[:7].lower() == "bearer " else ""
        if not token or not hmac.compare_digest(gegeben.encode("utf-8"), token.encode("utf-8")):
            self._antworte(401, fehler(None, ERR_REQUEST, "Token fehlt oder ist falsch"),
                           {"WWW-Authenticate": 'Bearer realm="brain-kit"'}, schliessen=True)
            return False
        return True

    def _abweisen(self, status: int) -> None:
        self._antworte(status, fehler(None, ERR_REQUEST, "nur POST /mcp"), {"Allow": "POST"}, schliessen=True)

    do_GET = do_PUT = do_DELETE = do_PATCH = do_OPTIONS = lambda self: self._abweisen(405)  # noqa: E731

    def do_HEAD(self) -> None:
        self._abweisen(405)

    def do_POST(self) -> None:
        s = self.server
        s.zuletzt = time.monotonic()
        if not self._zugang_ok():
            return
        if self.path.split("?")[0] != "/mcp":
            self._antworte(404, fehler(None, ERR_METHOD, "nur /mcp"), schliessen=True)
            return
        if "chunked" in self.headers.get("Transfer-Encoding", "").lower():
            self._antworte(411, fehler(None, ERR_REQUEST, "Content-Length erforderlich"), schliessen=True)
            return
        laenge = self.headers.get("Content-Length", "")
        if not laenge.isdigit():
            self._antworte(411, fehler(None, ERR_REQUEST, "Content-Length erforderlich"), schliessen=True)
            return
        if int(laenge) > MAX_BODY:
            if int(laenge) <= 16 * MAX_BODY:
                # Mitlesen und verwerfen: Sonst setzt das Betriebssystem die Verbindung zurück, bevor
                # der Client die Antwort sieht (unter Windows als WinError 10053).
                rest = int(laenge)
                while rest > 0:
                    teil = self.rfile.read(min(rest, 65536))
                    if not teil:
                        break
                    rest -= len(teil)
            self._antworte(413, fehler(None, ERR_REQUEST, f"Anfrage über {MAX_BODY} Bytes"), schliessen=True)
            return
        roh = self.rfile.read(int(laenge))
        try:
            nachricht = json.loads(roh.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            self._antworte(400, fehler(None, ERR_PARSE, "kein gültiges JSON"))
            return
        status, antwort = bearbeite(nachricht, self.headers.get("MCP-Protocol-Version"), s.quelle, s.start)
        self._antworte(status, antwort)


# --- Zustand und Lebenszyklus ------------------------------------------------------------------------

def pid_datei(root: Path, anlegen: bool = True) -> Path:
    return kitconfig.zustandsordner(root, anlegen) / "mcp.pid"


def port_datei(root: Path, anlegen: bool = True) -> Path:
    return kitconfig.zustandsordner(root, anlegen) / "mcp.port"


def raeume_zustand_auf(root: Path, pid: int) -> None:
    try:
        if pid_datei(root).read_text(encoding="utf-8").strip() == str(pid):
            pid_datei(root).unlink(missing_ok=True)
            port_datei(root).unlink(missing_ok=True)
    except OSError:
        pass


def leerlauf_wache(server: DienstServer, ende: threading.Event) -> None:
    pause = max(0.2, min(30.0, server.leerlauf_s / 4))
    while not ende.wait(pause):
        if time.monotonic() - server.zuletzt > server.leerlauf_s:
            server.protokoll(f"Leerlauf von {server.leerlauf_s:.0f} s: beendet sich")
            threading.Thread(target=server.shutdown, daemon=True).start()
            return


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
    leerlauf = float(opt("--leerlauf", os.environ.get("BRAIN_KIT_MCP_LEERLAUF_S") or DEFAULT_LEERLAUF_S))
    if root_arg:
        os.environ["BRAIN_ROOT"] = root_arg
    root = kitconfig.brain_root()
    if root is None:
        print("BRAIN_ROOT ist nicht gesetzt oder kein Ordner.", file=sys.stderr)
        return 2
    wurzeln = kitconfig.alle_wurzeln()
    lege_token_an(root)
    try:
        server = DienstServer(port, root, wurzeln, leerlauf)
    except OSError as e:
        print(f"Port {port} nicht bindbar ({e}); läuft der Dienst schon?", file=sys.stderr)
        return 3
    pid = os.getpid()
    pid_datei(root).write_text(str(pid), encoding="utf-8")
    port_datei(root).write_text(str(server.port), encoding="utf-8")
    ende = threading.Event()
    threading.Thread(target=leerlauf_wache, args=(server, ende), daemon=True).start()

    def beenden(*_: Any) -> None:
        threading.Thread(target=server.shutdown, daemon=True).start()

    for sig in (signal.SIGINT, getattr(signal, "SIGTERM", None), getattr(signal, "SIGBREAK", None)):
        if sig is not None:
            try:
                signal.signal(sig, beenden)
            except (ValueError, OSError):
                pass
    server.protokoll(f"gestartet: PID {pid}, Port {server.port}, Leerlauf {leerlauf:.0f} s, "
                     f"{len(wurzeln)} Wurzel(n)")
    try:
        server.serve_forever(poll_interval=0.25)
    finally:
        ende.set()
        server.server_close()
        raeume_zustand_auf(root, pid)
        server.protokoll("beendet")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))

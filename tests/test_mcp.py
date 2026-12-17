"""Teil C: der gemeinsame lokale MCP-Dienst (Streamable HTTP, nur lesend, nur 127.0.0.1)."""
from __future__ import annotations

import http.client
import json
import os
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

import kitconfig
from conftest import PLUGIN, lade_modul, schreibe_node
from index import BrainIndex

TAGS = "kaniferrol, rotation, ablauf, test"
MODERN = {"MCP-Protocol-Version": "2026-07-28"}
META = {"_meta": {"io.modelcontextprotocol/protocolVersion": "2026-07-28",
                  "io.modelcontextprotocol/clientCapabilities": {}}}


def freier_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Dienst:
    def __init__(self, modul, server, token):
        self.m, self.server, self.token = modul, server, token  # scrub-ok
        self.port = server.port

    def post(self, body, *, headers=None, token="richtig", host=None, roh=None, pfad="/mcp", methode="POST"):  # scrub-ok
        h = {"Content-Type": "application/json"}
        if token == "richtig":
            h["Authorization"] = f"Bearer {self.token}"
        elif token:
            h["Authorization"] = f"Bearer {token}"
        h.update(headers or {})
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            if host is not None:
                c.putrequest(methode, pfad, skip_host=True)
                c.putheader("Host", host)
                for k, v in h.items():
                    c.putheader(k, v)
                data = roh if roh is not None else json.dumps(body).encode("utf-8")
                c.putheader("Content-Length", str(len(data)))
                c.endheaders(data)
            else:
                data = roh if roh is not None else (None if body is None else json.dumps(body).encode("utf-8"))
                c.request(methode, pfad, body=data, headers=h)
            r = c.getresponse()
            antwort = r.read()
            return r.status, (json.loads(antwort) if antwort else None), dict(r.getheaders())
        finally:
            c.close()

    def rpc(self, methode, params=None, id_=1, modern=True, **kw):
        p = dict(params or {})
        if modern:
            p = {**p, **META}
        headers = {**(MODERN if modern else {}), **kw.pop("headers", {})}
        return self.post({"jsonrpc": "2.0", "id": id_, "method": methode, "params": p}, headers=headers, **kw)

    def werkzeug(self, name, **args):
        status, antwort, _ = self.rpc("tools/call", {"name": name, "arguments": args})
        assert status == 200, antwort
        res = antwort["result"]
        return res["content"][0]["text"], res["isError"]


@pytest.fixture
def dienst(vault, monkeypatch):
    monkeypatch.setenv("BRAIN_ROOT", str(vault))
    m = lade_modul("mcp_server_test", PLUGIN / "mcp" / "server.py")
    m.lege_token_an(vault)
    server = m.DienstServer(0, vault, kitconfig.alle_wurzeln(), 3600)
    server.quelle.ttl_s = 0  # Tests schreiben Dateien und fragen sofort
    t = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
    t.start()
    yield Dienst(m, server, m.lies_token(vault))
    server.shutdown()
    server.server_close()


# --- Protokoll: Handshake und zustandslos -----------------------------------------------------------

def test_client_mit_handshake_initialize_initialized_list_call_ping(dienst):
    status, a, kopf = dienst.rpc("initialize", {"protocolVersion": "2025-11-25", "capabilities": {},
                                                "clientInfo": {"name": "t", "version": "1"}}, modern=False)
    assert status == 200 and a["result"]["protocolVersion"] == "2025-11-25"
    assert "tools" in a["result"]["capabilities"] and a["result"]["serverInfo"]["name"] == "brain-kit"
    assert "Mcp-Session-Id" not in kopf and "mcp-session-id" not in {k.lower() for k in kopf}
    assert kopf["Content-Type"].startswith("application/json")
    s2, leer, _ = dienst.post({"jsonrpc": "2.0", "method": "notifications/initialized"})
    assert s2 == 202 and leer is None
    s3, liste, _ = dienst.rpc("tools/list", modern=False, id_=2)
    assert [t["name"] for t in liste["result"]["tools"]][:2] == ["brain_search", "brain_get"]
    assert "resultType" not in liste["result"]  # ältere Fassungen kennen das Feld nicht
    s4, p, _ = dienst.rpc("ping", modern=False, id_="x")
    assert p == {"jsonrpc": "2.0", "id": "x", "result": {}}
    text, fehler = dienst.werkzeug("brain_search", query="Postgres Festplatte voll")
    assert not fehler and "postgres-diskvoll" in text


def test_aeltere_initialize_versionen_werden_ausgehandelt(dienst):
    for gewollt, erwartet in (("2025-06-18", "2025-06-18"), ("2025-03-26", "2025-03-26"),
                              ("2024-11-05", "2025-11-25"), ("2099-01-01", "2025-11-25")):
        _, a, _ = dienst.rpc("initialize", {"protocolVersion": gewollt}, modern=False)
        assert a["result"]["protocolVersion"] == erwartet


def test_zustandsloser_client_ohne_handshake_server_discover_und_aufruf(dienst):
    s, a, _ = dienst.rpc("server/discover")
    r = a["result"]
    assert s == 200 and r["resultType"] == "complete" and "2026-07-28" in r["supportedVersions"]
    assert r["_meta"]["io.modelcontextprotocol/serverInfo"]["name"] == "brain-kit"
    assert r["ttlMs"] > 0 and r["cacheScope"] in ("public", "private")
    s, a, _ = dienst.rpc("tools/list")
    assert a["result"]["resultType"] == "complete" and a["result"]["ttlMs"] > 0
    s, a, _ = dienst.rpc("tools/call", {"name": "brain_stats", "arguments": {}})
    assert a["result"]["resultType"] == "complete" and a["result"]["isError"] is False
    # ganz ohne Versionsangabe (kein Header, kein _meta) wird bedient
    s, a, _ = dienst.post({"jsonrpc": "2.0", "id": 5, "method": "tools/call",
                           "params": {"name": "brain_stats", "arguments": {}}})
    assert s == 200 and a["result"]["isError"] is False


def test_nur_lesende_werkzeuge_und_stabile_reihenfolge(dienst):
    _, a, _ = dienst.rpc("tools/list")
    tools = a["result"]["tools"]
    assert [t["name"] for t in tools] == ["brain_search", "brain_get", "brain_neighbors", "brain_recent",
                                          "brain_due", "brain_stats"]
    assert all(t["annotations"]["readOnlyHint"] and not t["annotations"]["destructiveHint"] for t in tools)
    assert all(t["inputSchema"]["type"] == "object" for t in tools)
    assert not any(w in t["name"] for t in tools for w in ("write", "delete", "set", "create", "update"))
    _, b, _ = dienst.rpc("tools/list")
    assert b["result"]["tools"] == tools


def test_fehlerfaelle_im_protokoll(dienst):
    assert dienst.post(None, roh=b"{kaputt")[:2] == (400, {"jsonrpc": "2.0", "id": None,
                                                           "error": {"code": -32700, "message": "kein gültiges JSON"}})
    s, a, _ = dienst.post([{"jsonrpc": "2.0", "id": 1, "method": "ping"}])
    assert s == 400 and a["error"]["code"] == -32600
    s, a, _ = dienst.rpc("gibt/es/nicht", modern=False)
    assert s == 200 and a["error"]["code"] == -32601
    s, a, _ = dienst.rpc("gibt/es/nicht")
    assert s == 404 and a["error"]["code"] == -32601
    s, a, _ = dienst.rpc("tools/call", {"name": "brain_loeschen", "arguments": {}})
    assert a["error"]["code"] == -32602
    s, a, _ = dienst.rpc("tools/call", {"name": "brain_search", "arguments": "text"})
    assert a["error"]["code"] == -32602
    s, a, _ = dienst.rpc("ping", headers={"MCP-Protocol-Version": "1999-01-01"})
    assert s == 400 and a["error"]["code"] == -32022 and "2026-07-28" in a["error"]["data"]["supported"]
    s, a, _ = dienst.rpc("ping", headers={"MCP-Protocol-Version": "2025-11-25"})  # _meta sagt 2026-07-28
    assert s == 400 and a["error"]["code"] == -32020
    for methode in ("GET", "PUT", "DELETE"):
        s, _, kopf = dienst.post(None, methode=methode)
        assert s == 405 and kopf["Allow"] == "POST"
    assert dienst.post({}, pfad="/anderswo")[0] == 404


# --- Werkzeuge ----------------------------------------------------------------------------------------

def test_werkzeug_search_limit_und_ungueltig_gekennzeichnet(dienst, vault):
    schreibe_node(vault / "claims", "abgelaufen-regel", tags=TAGS, extra="invalid_at: 2026-01-05\n",
                  rumpf="[[postgres]]\n")
    schreibe_node(vault / "claims", "gueltige-regel", tags=TAGS, rumpf="[[postgres]]\n")
    text, fehler = dienst.werkzeug("brain_search", query="kaniferrol rotation ablauf", limit=5)
    zeilen = text.splitlines()
    assert not fehler and "gueltige-regel" in zeilen[1] and "abgelaufen-regel" in zeilen[2]
    assert "[UNGÜLTIG]" in zeilen[2] and "[UNGÜLTIG]" not in zeilen[1] and "abgelaufen seit 2026-01-05" in zeilen[2]
    text, _ = dienst.werkzeug("brain_search", query="Postgres Festplatte voll", limit=1)
    assert len(text.splitlines()) == 2
    text, fehler = dienst.werkzeug("brain_search", query="xyzzyunbekannt")
    assert not fehler and "nichts gefunden" in text
    assert dienst.werkzeug("brain_search", query="  ")[1] is True
    assert dienst.werkzeug("brain_search", query="x", limit="viele")[1] is True


def test_werkzeug_get_liefert_volltext_und_kennzeichnet_ungueltiges(dienst, vault):
    text, fehler = dienst.werkzeug("brain_get", slug="postgres")
    assert not fehler and text.startswith("slug: postgres\npfad: entities/postgres.md\ngültig: ja")
    assert "\n---\n---\nname: postgres" in text and "[[" in text
    schreibe_node(vault / "claims", "alt-regel", tags=TAGS, extra="superseded_by: postgres\n", rumpf="x [[postgres]]\n")
    text, _ = dienst.werkzeug("brain_get", slug="alt-regel")
    assert "gültig: NEIN (abgelöst durch postgres)" in text
    text, fehler = dienst.werkzeug("brain_get", slug="gibt-es-nicht")
    assert fehler and "kein Node" in text


def test_werkzeug_get_kuerzt_lange_dateien(dienst, vault):
    schreibe_node(vault / "claims", "riesig", tags=TAGS, rumpf=("Zeile mit Inhalt. " * 4000) + "[[postgres]]\n")
    text, fehler = dienst.werkzeug("brain_get", slug="riesig")
    assert not fehler and "[gekürzt bei" in text and len(text) <= 24_100


def test_werkzeug_neighbors_tiefe_und_obergrenze(dienst):
    text, fehler = dienst.werkzeug("brain_neighbors", slug="postgres")
    assert not fehler and "Tiefe 1:" in text and "Tiefe 2:" not in text
    text2, _ = dienst.werkzeug("brain_neighbors", slug="postgres", depth=2)
    assert "Tiefe 2:" in text2
    text3, fehler = dienst.werkzeug("brain_neighbors", slug="postgres", depth=7)  # wird auf 2 begrenzt
    assert not fehler and "Tiefe 3" not in text3 and "Tiefe 2:" in text3
    assert dienst.werkzeug("brain_neighbors", slug="gibt-es-nicht")[1] is True


def test_werkzeug_recent_due_stats(dienst, vault):
    alt = vault / "claims" / "postgres-diskvoll-nur-ueber-dateisystem-diagnostizierbar.md"
    os.utime(alt, (1_700_000_000, 1_700_000_000))
    schreibe_node(vault / "claims", "ganz-neu", tags=TAGS, rumpf="[[postgres]]\n")
    schreibe_node(vault / "claims", "wiedervorlage", tags=TAGS, extra="review_after: 2026-02-01\n", rumpf="[[postgres]]\n")
    schreibe_node(vault / "claims", "aus-und-vorbei", tags=TAGS, extra="invalid_at: 2026-01-10\n", rumpf="[[postgres]]\n")
    text, _ = dienst.werkzeug("brain_recent", limit=3)
    zeilen = text.splitlines()
    assert len(zeilen) == 3 and all(z[:4].isdigit() for z in zeilen)
    assert dienst.werkzeug("brain_recent", limit=50)[0].splitlines()[-1].find("postgres-diskvoll-nur") != -1
    due, _ = dienst.werkzeug("brain_due")
    assert "wiedervorlage" in due and "Prüfung fällig seit 2026-02-01" in due
    assert "aus-und-vorbei" in due and "Abgelaufen seit 2026-01-10" in due and "ganz-neu" not in due
    stats, _ = dienst.werkzeug("brain_stats")
    st = json.loads(stats)
    assert st["nodes"] == 12 and st["typen"]["claim"] >= 4 and st["suche"] == "dateien"
    assert st["pruefung_faellig"] == 1 and st["ungueltig"] == 1 and st["pid"] == os.getpid()


def test_antworten_sind_begrenzt(dienst, vault):
    for i in range(60):
        schreibe_node(vault / "claims", f"lang-{i:02d}", tags=TAGS,
                      beschreibung="sehr lange Beschreibung " * 30, rumpf="[[postgres]]\n")
    text, _ = dienst.werkzeug("brain_search", query="kaniferrol rotation ablauf", limit=20)
    assert len(text) <= 24_100
    assert all(len(z) < 420 for z in text.splitlines())


def test_dienst_nutzt_den_index_wenn_er_frisch_ist(dienst, vault):
    ohne, _ = dienst.werkzeug("brain_search", query="Wartungsfenster Datenbank Umzug")
    BrainIndex([vault]).aktualisiere()
    mit, _ = dienst.werkzeug("brain_search", query="Wartungsfenster Datenbank Umzug")
    assert "den Index" in mit and "die Dateien" in ohne
    assert mit.splitlines()[1:] == ohne.splitlines()[1:]
    assert json.loads(dienst.werkzeug("brain_stats")[0])["suche"] == "index"
    for name, args in (("brain_get", {"slug": "postgres"}), ("brain_neighbors", {"slug": "postgres", "depth": 2}),
                       ("brain_recent", {}), ("brain_due", {})):
        assert dienst.werkzeug(name, **args)[1] is False, name
    assert "Verlinkt von:" in dienst.werkzeug("brain_neighbors", slug="postgres")[0]


# --- Sicherheit ----------------------------------------------------------------------------------------------

def test_falsches_oder_fehlendes_token_ist_401(dienst):
    for token in ("falsch", "", None):
        s, a, kopf = dienst.rpc("ping", token=token)
        assert s == 401 and kopf["WWW-Authenticate"].startswith("Bearer"), token
    assert dienst.rpc("ping", headers={"Authorization": "Basic " + dienst.token}, token=None)[0] == 401  # scrub-ok


def test_fremder_origin_oder_host_ist_403_auch_mit_gueltigem_token(dienst):
    for origin in ("https://boese.example", "http://localhost.boese.example", "null",
                   f"http://127.0.0.1:{dienst.port + 1}"):
        assert dienst.rpc("ping", headers={"Origin": origin})[0] == 403, origin
    for host in ("boese.example", f"boese.example:{dienst.port}", "127.0.0.1.boese.example", "10.0.0.5:80"):
        assert dienst.rpc("ping", host=host)[0] == 403, host
    # gleicher Host und Origin: erlaubt
    assert dienst.rpc("ping", headers={"Origin": f"http://127.0.0.1:{dienst.port}"})[0] == 200
    assert dienst.rpc("ping", host=f"localhost:{dienst.port}")[0] == 200


def test_bindet_nur_an_127_0_0_1(dienst):
    assert dienst.server.server_address[0] == "127.0.0.1"
    assert dienst.server.socket.getsockname()[0] == "127.0.0.1"


def test_pfad_ausbruch_ueber_den_slug_scheitert(dienst, tmp_path):
    geheim = tmp_path / "aussen.md"
    geheim.write_text("---\nname: aussen\n---\nGEHEIMER INHALT\n", encoding="utf-8")
    for slug in ("../aussen", "..\\aussen", "../../etc/passwd", "/etc/passwd", "C:\\Windows\\win.ini",
                 str(geheim), str(geheim.with_suffix("")), "claims/../../aussen", "a\x00b", ".." , "x" * 300):
        text, fehler = dienst.werkzeug("brain_get", slug=slug)
        assert fehler and "GEHEIMER" not in text, slug
        assert dienst.werkzeug("brain_neighbors", slug=slug)[1] is True


def test_symlink_aus_der_wurzel_heraus_wird_nicht_gelesen(dienst, vault, tmp_path):
    geheim = tmp_path / "aussen.md"
    geheim.write_text("---\nname: aussen\ndescription: d\ntype: claim\ntags: [a,b,c,d]\ndate: 2026-01-01\n---\nGEHEIMER INHALT\n",
                      encoding="utf-8")
    try:
        (vault / "claims" / "verweis.md").symlink_to(geheim)
    except (OSError, NotImplementedError):
        pytest.skip("Symlinks sind hier nicht erlaubt")
    text, fehler = dienst.werkzeug("brain_get", slug="verweis")
    assert fehler and "außerhalb" in text and "GEHEIMER" not in text


def test_sichere_datei_direkt(dienst, vault, tmp_path):
    from brain_graph import Node
    m = dienst.m
    innen = Node("x", "x", "x", "", "claim", [], "", vault / "entities" / "postgres.md", vault)
    assert m.sichere_datei(innen, [vault]) == (vault / "entities" / "postgres.md").resolve()
    aussen = Node("x", "x", "x", "", "claim", [], "", tmp_path / "aussen.md", tmp_path)
    (tmp_path / "aussen.md").write_text("x", encoding="utf-8")
    with pytest.raises(m.ToolFehler):
        m.sichere_datei(aussen, [vault])
    nicht_md = vault / "check.py"
    with pytest.raises(m.ToolFehler):
        m.sichere_datei(Node("c", "c", "c", "", "claim", [], "", nicht_md, vault), [vault])


def test_anfragegroesse_ist_begrenzt(dienst):
    s, a, _ = dienst.post(None, roh=b"x" * (65 * 1024))
    assert s == 413
    sock = socket.create_connection(("127.0.0.1", dienst.port), timeout=5)
    sock.sendall((f"POST /mcp HTTP/1.1\r\nHost: 127.0.0.1:{dienst.port}\r\nAuthorization: Bearer {dienst.token}\r\n"
                  "Transfer-Encoding: chunked\r\n\r\n0\r\n\r\n").encode())
    assert b" 411 " in sock.recv(4096).split(b"\r\n")[0] + b" "
    sock.close()


def test_token_datei_nur_fuer_den_nutzer_wo_moeglich(dienst, vault):
    pfad = dienst.m.token_datei(vault)
    assert pfad.parent == vault / ".state" and len(pfad.read_text(encoding="ascii")) >= 32
    if os.name != "nt":
        assert (pfad.stat().st_mode & 0o777) == 0o600


def test_tokenwechsel_gilt_sofort_ohne_neustart(dienst, vault):
    alt = dienst.token
    dienst.m.lege_token_an(vault, erneuern=True)
    assert dienst.m.lies_token(vault) != alt
    assert dienst.rpc("ping", token=alt)[0] == 401  # scrub-ok
    assert dienst.rpc("ping", token=dienst.m.lies_token(vault))[0] == 200


def test_zwei_gleichzeitige_clients(dienst):
    fehler: list[BaseException] = []

    def client(nr: int):
        try:
            for i in range(25):
                if nr == 0:
                    text, err = dienst.werkzeug("brain_search", query="Postgres Festplatte voll")
                    assert not err and "postgres-diskvoll" in text
                else:
                    text, err = dienst.werkzeug("brain_get", slug="postgres")
                    assert not err and "name: postgres" in text
        except BaseException as e:  # noqa: BLE001
            fehler.append(e)

    ts = [threading.Thread(target=client, args=(n,)) for n in (0, 1, 0, 1)]
    for t in ts:
        t.start()
    for t in ts:
        t.join(60)
    assert not fehler, fehler


# --- Lebenszyklus: start, zweiter Start, stop, Leerlauf ------------------------------------------------------

def cli(vault, *args, port=None, env=None):
    e = {**os.environ, "BRAIN_ROOT": str(vault), **(env or {})}
    for k in ("BRAIN_KIT_MCP", "BRAIN_ROOTS"):
        e.pop(k, None) if k not in (env or {}) else None
    if port:
        e["BRAIN_KIT_MCP_PORT"] = str(port)
    return subprocess.run([sys.executable, str(PLUGIN / "scripts" / "brain_mcp.py"), *args],
                          capture_output=True, text=True, encoding="utf-8", env=e, timeout=60)


@pytest.fixture
def lebenszyklus(vault):
    port = freier_port()
    yield vault, port
    cli(vault, "stop", port=port)


def test_start_zweiter_start_status_stop(lebenszyklus):
    vault, port = lebenszyklus
    assert cli(vault, "status", port=port).returncode == 1
    r = cli(vault, "start", port=port)
    assert r.returncode == 0 and "Gestartet" in r.stdout, r.stdout + r.stderr
    pid1 = int((vault / ".state" / "mcp.pid").read_text())
    assert int((vault / ".state" / "mcp.port").read_text()) == port
    s = cli(vault, "status", port=port)
    assert s.returncode == 0 and str(pid1) in s.stdout and f"127.0.0.1:{port}" in s.stdout
    r2 = cli(vault, "start", port=port)  # zweiter Start: erkennt den laufenden Dienst, tut nichts
    assert r2.returncode == 0 and "Läuft bereits" in r2.stdout and "Nichts getan" in r2.stdout
    assert int((vault / ".state" / "mcp.pid").read_text()) == pid1
    # der Dienst antwortet wirklich, mit dem Token aus der Datei
    token = (vault / ".state" / "mcp-token").read_text().strip()  # scrub-ok
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    c.request("POST", "/mcp", body=json.dumps({"jsonrpc": "2.0", "id": 1, "method": "ping"}),
              headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    r = c.getresponse()
    assert r.status == 200 and r.getheader("X-Brain-Kit-Pid") == str(pid1)
    c.close()
    st = cli(vault, "stop", port=port)
    assert st.returncode == 0 and "Beendet" in st.stdout, st.stdout + st.stderr
    assert not (vault / ".state" / "mcp.pid").exists() and not (vault / ".state" / "mcp.port").exists()
    assert cli(vault, "status", port=port).returncode == 1
    with pytest.raises(OSError):
        socket.create_connection(("127.0.0.1", port), timeout=2)
    assert "Läuft nicht" in cli(vault, "stop", port=port).stdout


def test_dienst_bleibt_steuerbar_wenn_state_ordner_fehlt(lebenszyklus):
    """Mangel: `.state/` weg (z. B. `git clean -fdX`), Dienst läuft weiter -> status/stop/start müssen ihn finden."""
    import shutil
    vault, port = lebenszyklus
    assert cli(vault, "start", port=port).returncode == 0
    pid = int((vault / ".state" / "mcp.pid").read_text())
    shutil.rmtree(vault / ".state")
    s = cli(vault, "status", port=port)
    assert s.returncode == 0 and str(pid) in s.stdout, s.stdout + s.stderr
    shutil.rmtree(vault / ".state")
    r = cli(vault, "start", port=port)
    assert r.returncode == 0 and "Läuft bereits" in r.stdout, r.stdout + r.stderr
    shutil.rmtree(vault / ".state")
    st = cli(vault, "stop", port=port)
    assert st.returncode == 0 and "Beendet" in st.stdout, st.stdout + st.stderr
    with pytest.raises(OSError):
        socket.create_connection(("127.0.0.1", port), timeout=2)


def test_start_hook_ist_opt_in(vault, monkeypatch):
    trigger = lade_modul("trigger_mcp", PLUGIN / "hooks" / "compile_trigger.py")
    gestartet = []
    monkeypatch.setattr(trigger.subprocess, "Popen", lambda befehl, **kw: gestartet.append(befehl))
    monkeypatch.setenv("BRAIN_ROOT", str(vault))
    assert trigger.starte_mcp(vault) is False and gestartet == []
    monkeypatch.setenv("BRAIN_KIT_MCP", "an")
    assert trigger.starte_mcp(vault) is True
    assert gestartet[0][-2:] == [str(PLUGIN / "scripts" / "brain_mcp.py"), "start"]


def test_leerlauf_beendet_den_dienst_von_selbst(lebenszyklus):
    vault, port = lebenszyklus
    assert cli(vault, "start", "--leerlauf", "1.5", port=port).returncode == 0
    pid = int((vault / ".state" / "mcp.pid").read_text())
    ende = time.time() + 20
    while time.time() < ende and (vault / ".state" / "mcp.pid").exists():
        time.sleep(0.3)
    assert not (vault / ".state" / "mcp.pid").exists(), "Dienst hat sich nicht beendet"
    assert cli(vault, "status", port=port).returncode == 1
    assert "beendet" in (vault / ".state" / "mcp.log").read_text(encoding="utf-8")
    assert pid


def test_ohne_brain_root_tut_nichts():
    r = subprocess.run([sys.executable, str(PLUGIN / "scripts" / "brain_mcp.py"), "start"], capture_output=True,
                       text=True, encoding="utf-8", env={k: v for k, v in os.environ.items() if not k.startswith("BRAIN_")})
    assert r.returncode == 2


def test_config_ohne_token_und_header_helfer(vault):
    m = lade_modul("mcp_cfg", PLUGIN / "mcp" / "server.py")
    os.environ["BRAIN_ROOT"] = str(vault)
    try:
        m.lege_token_an(vault)
    finally:
        del os.environ["BRAIN_ROOT"]
    token = m.lies_token(vault)
    r = cli(vault, "config", port=4711)
    assert r.returncode == 0 and "claude mcp add-json --scope local brain" in r.stdout
    assert "http://127.0.0.1:4711/mcp" in r.stdout and "headersHelper" in r.stdout and token not in r.stdout
    r = cli(vault, "config", "--mit-token", port=4711)
    assert "claude mcp add --transport http --scope local brain http://127.0.0.1:4711/mcp" in r.stdout
    assert token in r.stdout
    h = cli(vault, "header")
    assert json.loads(h.stdout) == {"Authorization": f"Bearer {token}"}
    (vault / ".state" / "mcp-token").unlink()
    assert cli(vault, "header").returncode == 1


def test_plugin_manifest_enthaelt_keine_erfundenen_felder():
    manifest = json.loads((PLUGIN / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
    erlaubt = {"name", "version", "description", "author", "license"}
    assert set(manifest) <= erlaubt  # mcpServers o. Ä. nur, wenn die Doku es belegt; hier bewusst nicht

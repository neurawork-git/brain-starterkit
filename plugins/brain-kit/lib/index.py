"""SQLite-Volltextindex über die Markdown-Dateien: abgeleitet, löschbar, nur Standardbibliothek.

Die Markdown-Dateien bleiben die einzige Wahrheit. Der Index liegt unter
`$BRAIN_ROOT/.index/brain.sqlite` (gitignored), enthält nichts, was nicht in den Dateien
steht, und wird bei Bedarf aus ihnen neu gebaut. Löschen ist immer gefahrlos.

Aufbau:
  nodes(slug, wurzel, pfad, typ, titel, beschreibung, tags, valid_from, invalid_at,
        superseded_by, reviewed_at, mtime, groesse, ...)   ein Node je Datei, dazu die Felder,
                                                           die die Suche braucht
  kanten(von, nach)                                        Wikilinks, `von` = nodes.id
  fts                                                      FTS5 über Titel (mit Slug),
                                                           Beschreibung, Tags und Text, Tokenizer
                                                           unicode61 mit remove_diacritics, bm25
                                                           mit Feldgewichten

Inkrementell: Beim Aktualisieren werden nur Dateien neu gelesen, deren Änderungszeit
(`mtime_ns`) oder Größe von der Zeile abweicht; entfernte Dateien fliegen raus. Mehrere Wurzeln
(`BRAIN_ROOTS`) stehen im selben Index; ändert sich die Liste der Wurzeln, wird neu gebaut.
Dateien ohne Kopf stehen mit `kein_node = 1` drin, damit sie nicht bei jedem Lauf neu gelesen werden.

Gleichzeitiges Arbeiten: WAL und `busy_timeout`. Leser blockieren nie, Schreiber warten
höchstens `busy_timeout` auf die Schreibsperre und geben dann auf, statt zu hängen.

Umlaute: Text und Suchbegriffe laufen durch dieselbe Faltung wie die Dateisuche
(`brain_graph.falte`: ä wird ae, ß wird ss), weil Slugs ASCII sind und Prompts echte Umlaute
tragen; `remove_diacritics` des Tokenizers fängt die übrigen Akzente (é, ñ).

Rückfall: Fehlt FTS5, ist die Datei defekt oder nicht lesbar, die Wurzeln passen nicht oder der
Index ist nicht frisch, benutzt `lade_graph` die bisherige Dateisuche (`BrainGraph`) und nennt
den Grund. Der Index ist eine Beschleunigung, nie eine Voraussetzung.
"""
from __future__ import annotations

import contextlib
import json
import os
import sqlite3
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any

import brain_graph
from brain_graph import (_SPLIT, BODY_CHARS, INDEXDATEIEN, TEIL_MIN, W_BODY, W_DESC, W_STRONG, W_TEIL,  # noqa: F401
                         BrainGraph, Node, bewerte, falte, gewicht, heute_iso, norm, parse_node)

SCHEMA = 3
ORDNER = ".index"
DATEI = "brain.sqlite"
# Wie viele Treffer der FTS-Vorauswahl neu bewertet werden. Alles darunter ist exakt wie die
# Dateisuche; darüber entscheidet bm25, welche 4000 überhaupt in die Rangfolge kommen.
KANDIDATEN = 4000
BUSY_MS = 3000
# bm25-Gewichte je Spalte (Titel und Slug, Beschreibung, Tags, Text): dieselben Größenordnungen
# wie die Dateisuche (Titel/Slug/Tags 3, Beschreibung 1, Text 0.4).
BM25 = (W_STRONG, W_DESC, W_STRONG, W_BODY)

_SPALTEN = ("slug", "wurzel_nr", "pfad", "typ", "titel", "name", "beschreibung", "tags", "datum",
            "valid_from", "review_after", "invalid_at", "superseded_by", "asserted_by", "quellen",
            "reviewed_by", "reviewed_at", "ungueltig", "slugnorm", "namenorm", "kein_node",
            "mtime", "groesse")


def gewicht_schnell(t: str, stark: set[str], schwach: set[str], body: set[str], stark_s: str, schwach_s: str,
                    stamm: set[str]) -> float:
    """Dasselbe Ergebnis wie `brain_graph.gewicht`, aber die Teiltreffer ohne Schleife über alle Wörter:
    `stark_s`/`schwach_s` sind die Wörter als ' wort1 wort2 ...', `stamm` die Wortanfänge des Begriffs ab
    fünf Zeichen. Ein Wort, das mit `t` beginnt, steht als ' t' im Text; ein Wort, mit dem `t` beginnt,
    ist ein Element von `stamm`. Ein Test hält beide Fassungen gleich."""
    if t in stark:
        return W_STRONG
    if len(t) <= 2 or t.isdigit():
        return 0.0
    if t in schwach:
        return W_DESC
    if t in body:
        return W_BODY
    if len(t) >= TEIL_MIN:
        if f" {t}" in stark_s or not stamm.isdisjoint(stark):
            return W_STRONG * W_TEIL
        if f" {t}" in schwach_s or not stamm.isdisjoint(schwach):
            return W_DESC * W_TEIL
    return 0.0


def _woerter(gefaltet: str) -> set[str]:
    """Wörter eines schon gefalteten Feldes (die Spalten des Index sind es), wie `brain_graph._tokens`."""
    return set(_SPLIT.split(gefaltet))


class IndexFehler(Exception):
    """Der Index ist nicht benutzbar (Grund im Text); der Aufrufer fällt auf die Dateisuche zurück."""


def index_pfad(root: Path | str, ordner: Path | str | None = None) -> Path:
    return Path(ordner) / DATEI if ordner else Path(root) / ORDNER / DATEI


def fts5_verfuegbar() -> bool:
    try:
        c = sqlite3.connect(":memory:")
        try:
            c.execute("CREATE VIRTUAL TABLE t USING fts5(x)")
        finally:
            c.close()
        return True
    except sqlite3.Error:
        return False


def _skip_ordner(name: str) -> bool:
    return name.startswith(".") or name.startswith("_") or name == "templates"


def scanne_wurzel(wurzel: Path):
    """(relativer Pfad mit /, mtime_ns, Größe) aller Node-Dateien: dieselbe Auswahl wie
    `brain_graph.knoten_dateien`, aber mit `os.scandir`, dessen Dateistatus unter Windows schon
    in der Verzeichnisliste steckt (kein zusätzlicher Aufruf je Datei)."""
    stapel = [("", str(wurzel))]
    while stapel:
        rel, ordner = stapel.pop()
        try:
            it = os.scandir(ordner)
        except OSError:
            continue
        with it:
            for e in it:
                name = e.name
                if name.startswith("."):
                    continue
                try:
                    if e.is_dir(follow_symlinks=True):
                        if not _skip_ordner(name):
                            stapel.append((f"{rel}{name}/", e.path))
                        continue
                    if not e.is_file(follow_symlinks=True):
                        continue
                except OSError:
                    continue
                if not name.lower().endswith(".md") or name.startswith("_") or name in INDEXDATEIEN:
                    continue
                try:
                    st = e.stat()
                except OSError:
                    continue
                yield f"{rel}{name}", st.st_mtime_ns, st.st_size


class BrainIndex:
    def __init__(self, wurzeln: list[Path | str], ordner: Path | str | None = None):
        if not wurzeln:
            raise IndexFehler("keine Wurzel")
        self.wurzeln = [Path(w) for w in wurzeln]
        self.datei = index_pfad(self.wurzeln[0], ordner)

    # --- Verbindung ----------------------------------------------------------------------

    def _wurzel_namen(self) -> list[str]:
        return [Path(w).resolve().as_posix() for w in self.wurzeln]

    def verbinde(self, anlegen: bool = False, busy_ms: int = BUSY_MS) -> sqlite3.Connection:
        if not anlegen and not self.datei.is_file():
            raise IndexFehler("kein Index vorhanden")
        if anlegen:
            ordner = self.datei.parent
            neu = not ordner.exists()
            ordner.mkdir(parents=True, exist_ok=True)
            # Der Ordner schützt sich selbst: Die DB enthält den Volltext aller Wurzeln (auch Team-Wurzeln)
            # und darf nie in ein Git des Vaults geraten, egal was dessen .gitignore kennt. Nur in einem Ordner,
            # den das Kit angelegt hat oder der nur Indexdateien enthält: ein bestehender Ordner mit anderen
            # Dateien (`--ordner` auf ein fremdes Verzeichnis) bekäme sonst ein `*`, das auch sie verbirgt.
            schutz = ordner / ".gitignore"
            if not schutz.exists():
                fremd = [p.name for p in ordner.iterdir() if not p.name.startswith(self.datei.name)]
                if neu or not fremd:
                    schutz.write_text("*\n", encoding="utf-8")
                else:
                    print(f"Hinweis: {ordner} enthält andere Dateien; keine .gitignore geschrieben. Den Index "
                          f"({self.datei.name}) bitte selbst vor Git schützen.", file=sys.stderr)
        con = None
        try:
            con = sqlite3.connect(str(self.datei), timeout=busy_ms / 1000, isolation_level=None)
            con.row_factory = sqlite3.Row
            con.execute(f"PRAGMA busy_timeout={int(busy_ms)}")
            con.execute("PRAGMA journal_mode=WAL")
            con.execute("PRAGMA synchronous=NORMAL")
            try:
                self._pruefe_schema(con)
            except (IndexFehler, sqlite3.Error):
                if not anlegen:
                    raise
                self._schema(con)  # nur beim ersten Mal oder nach einem Schemawechsel: Schreibzugriff
        except (sqlite3.Error, IndexFehler) as e:
            if con is not None:
                con.close()  # sonst hält Windows die Datei fest und sie ließe sich nicht neu bauen
            if isinstance(e, IndexFehler):
                raise
            raise IndexFehler(f"{type(e).__name__}: {e}") from e
        return con

    def _schema(self, con: sqlite3.Connection) -> None:
        if not fts5_verfuegbar():
            raise IndexFehler("SQLite ohne FTS5")
        con.execute("CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT)")
        alt = con.execute("SELECT value FROM meta WHERE key='schema'").fetchone()
        if alt is not None and alt["value"] != str(SCHEMA):
            self._leere(con)
            alt = None
        con.execute("""CREATE TABLE IF NOT EXISTS nodes(
            id INTEGER PRIMARY KEY, slug TEXT, wurzel TEXT, wurzel_nr INTEGER, pfad TEXT,
            typ TEXT, titel TEXT, name TEXT, beschreibung TEXT, tags TEXT, datum TEXT,
            valid_from TEXT, review_after TEXT, invalid_at TEXT, superseded_by TEXT,
            asserted_by TEXT, quellen TEXT, reviewed_by TEXT, reviewed_at TEXT, ungueltig TEXT,
            slugnorm TEXT, namenorm TEXT, kein_node INTEGER DEFAULT 0, verdeckt INTEGER DEFAULT 0,
            mtime INTEGER, groesse INTEGER)""")
        con.execute("CREATE UNIQUE INDEX IF NOT EXISTS nodes_pfad ON nodes(wurzel_nr, pfad)")
        con.execute("CREATE INDEX IF NOT EXISTS nodes_slug ON nodes(slugnorm)")
        con.execute("CREATE INDEX IF NOT EXISTS nodes_name ON nodes(namenorm)")
        con.execute("CREATE TABLE IF NOT EXISTS kanten(von INTEGER, nach TEXT)")
        con.execute("CREATE INDEX IF NOT EXISTS kanten_von ON kanten(von)")
        con.execute("CREATE INDEX IF NOT EXISTS kanten_nach ON kanten(nach)")
        for diak in ("2", "1"):  # `remove_diacritics 2` gibt es erst ab SQLite 3.27
            try:
                con.execute("CREATE VIRTUAL TABLE IF NOT EXISTS fts USING fts5("
                            "titel, beschreibung, tags, text, "
                            f"tokenize='unicode61 remove_diacritics {diak}')")
                break
            except sqlite3.OperationalError:
                if diak == "1":
                    raise
        con.execute("INSERT OR REPLACE INTO meta VALUES('schema', ?)", (str(SCHEMA),))

    def _pruefe_schema(self, con: sqlite3.Connection) -> None:
        zeile = con.execute("SELECT value FROM meta WHERE key='schema'").fetchone()
        if zeile is None or zeile["value"] != str(SCHEMA):
            raise IndexFehler("Schema veraltet: neu bauen")
        con.execute("SELECT count(*) FROM fts").fetchone()  # fehlt FTS5, scheitert das hier

    @staticmethod
    def _leere(con: sqlite3.Connection) -> None:
        for t in ("fts", "kanten", "nodes"):
            try:
                con.execute(f"DROP TABLE IF EXISTS {t}")
            except sqlite3.Error:
                pass
        con.execute("DELETE FROM meta")

    # --- Aktualisieren -------------------------------------------------------------------

    def scanne(self) -> dict[tuple[int, str], tuple[int, int]]:
        return {(nr, rel): (m, g) for nr, w in enumerate(self.wurzeln) if w.is_dir()
                for rel, m, g in scanne_wurzel(w)}

    def aktualisiere(self, frist_s: float | None = None, busy_ms: int = BUSY_MS,
                     nur_pruefen: bool = False, wurzeln_umbauen: bool = True) -> dict[str, Any]:
        """Gleicht den Index mit den Dateien ab. Ergebnis: Zähler und `vollstaendig` (False,
        wenn die Frist ablief, bevor alles eingelesen war; der Index ist dann nicht frisch).
        `nur_pruefen=True` ändert nichts und meldet nur, was abweicht. Mit `wurzeln_umbauen=False`
        (Hook) wird ein Index zu einer anderen Wurzelliste nicht angerührt, sondern als `IndexFehler`
        gemeldet: Ein Vollumbau gehört nicht in jeden Prompt, wenn Sitzungen mit wechselnden Listen
        abwechseln. `/index` baut ihn bewusst neu."""
        ende = time.perf_counter() + frist_s if frist_s is not None else None
        dateien = self.scanne()
        con = self.verbinde(anlegen=not nur_pruefen, busy_ms=busy_ms)
        try:
            wurzeln_alt = con.execute("SELECT value FROM meta WHERE key='wurzeln'").fetchone()
            namen = self._wurzel_namen()
            fremd = wurzeln_alt is not None and json.loads(wurzeln_alt["value"]) != namen
            if fremd and not wurzeln_umbauen:
                raise IndexFehler("Wurzeln weichen vom Index ab (`/index` baut ihn für diese Liste neu)")
            bekannt = {} if fremd else {
                (r["wurzel_nr"], r["pfad"]): (r["id"], r["mtime"], r["groesse"])
                for r in con.execute("SELECT id, wurzel_nr, pfad, mtime, groesse FROM nodes")}
            neu = [k for k in dateien if k not in bekannt]
            geaendert = [k for k in dateien if k in bekannt and bekannt[k][1:] != dateien[k]]
            weg = [k for k in bekannt if k not in dateien]
            ergebnis: dict[str, Any] = {
                "neu": len(neu), "geaendert": len(geaendert), "entfernt": len(weg),
                "unveraendert": len(dateien) - len(neu) - len(geaendert), "vollstaendig": True,
                "wurzeln_geaendert": bool(fremd)}
            if nur_pruefen or not (neu or geaendert or weg or fremd or wurzeln_alt is None):
                return ergebnis
            if con.in_transaction is False:
                con.execute("BEGIN IMMEDIATE")
            if fremd:
                con.execute("DELETE FROM fts")
                con.execute("DELETE FROM kanten")
                con.execute("DELETE FROM nodes")
                bekannt = {}
                neu, geaendert = list(dateien), []
                weg = []
            for k in weg:
                self._entferne(con, bekannt[k][0])
            gemacht = 0
            for k in neu + geaendert:
                if ende is not None and time.perf_counter() > ende:
                    ergebnis["vollstaendig"] = False
                    break
                if k in bekannt:
                    self._entferne(con, bekannt[k][0])
                self._schreibe(con, k[0], k[1], dateien[k])
                gemacht += 1
                if gemacht % 500 == 0:
                    con.execute("COMMIT")
                    con.execute("BEGIN IMMEDIATE")
            self._verdecke(con)
            con.execute("INSERT OR REPLACE INTO meta VALUES('wurzeln', ?)", (json.dumps(namen),))
            con.execute("INSERT OR REPLACE INTO meta VALUES('gebaut_am', ?)",
                        (datetime.now().astimezone().isoformat(timespec="seconds"),))
            con.execute("COMMIT")
            return ergebnis
        except sqlite3.Error as e:
            try:
                con.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            raise IndexFehler(f"{type(e).__name__}: {e}") from e
        finally:
            con.close()

    @staticmethod
    def _entferne(con: sqlite3.Connection, nr: int) -> None:
        con.execute("DELETE FROM fts WHERE rowid=?", (nr,))
        con.execute("DELETE FROM kanten WHERE von=?", (nr,))
        con.execute("DELETE FROM nodes WHERE id=?", (nr,))

    def _schreibe(self, con: sqlite3.Connection, nr: int, rel: str, stat: tuple[int, int]) -> None:
        wurzel = self.wurzeln[nr]
        pfad = wurzel / rel
        node = parse_node(pfad, wurzel, eigene=(nr == 0))
        mtime, groesse = stat
        if node is None:
            con.execute(
                "INSERT INTO nodes(slug, wurzel, wurzel_nr, pfad, kein_node, mtime, groesse, slugnorm, namenorm)"
                " VALUES(?,?,?,?,1,?,?,?,?)",
                (Path(rel).stem, wurzel.resolve().as_posix(), nr, rel, mtime, groesse,
                 norm(Path(rel).stem), ""))
            return
        cur = con.execute(
            "INSERT INTO nodes(slug, wurzel, wurzel_nr, pfad, typ, titel, name, beschreibung, tags, datum,"
            " valid_from, review_after, invalid_at, superseded_by, asserted_by, quellen, reviewed_by,"
            " reviewed_at, ungueltig, slugnorm, namenorm, kein_node, mtime, groesse)"
            " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,0,?,?)",
            (node.slug, wurzel.resolve().as_posix(), nr, rel, node.node_type, node.title, node.name,
             node.description, json.dumps(node.tags, ensure_ascii=False), node.timestamp,
             node.valid_from, node.review_after, node.invalid_at, node.superseded_by,
             node.asserted_by, json.dumps(node.sources, ensure_ascii=False), node.reviewed_by,
             node.reviewed_at, json.dumps(node.ungueltige_felder), norm(node.slug), norm(node.name),
             mtime, groesse))
        rowid = cur.lastrowid
        con.execute("INSERT INTO fts(rowid, titel, beschreibung, tags, text) VALUES(?,?,?,?,?)",
                    (rowid, falte(f"{node.title} {node.slug}"), falte(node.description),
                     falte(" ".join(node.tags)), falte(node.body)))
        if node.links:
            con.executemany("INSERT INTO kanten(von, nach) VALUES(?,?)", [(rowid, z) for z in node.links])

    @staticmethod
    def _verdecke(con: sqlite3.Connection) -> None:
        """Die frühere WURZEL gewinnt: Ein Node, dessen Dateiname schon in einer früheren Wurzel
        vorkommt, steht im Index, wird aber nicht gefunden (wie in `BrainGraph`)."""
        con.execute("UPDATE nodes SET verdeckt = CASE WHEN kein_node=0 AND EXISTS("
                    "SELECT 1 FROM nodes o WHERE o.wurzel_nr < nodes.wurzel_nr AND o.kein_node=0 "
                    "AND o.slugnorm = nodes.slugnorm) THEN 1 ELSE 0 END")

    # --- Status, Löschen, Prüfen -----------------------------------------------------------

    def status(self) -> dict[str, Any]:
        info: dict[str, Any] = {"datei": str(self.datei), "vorhanden": self.datei.is_file(),
                                "fts5": fts5_verfuegbar()}
        if not info["vorhanden"]:
            return info
        info["bytes"] = sum(p.stat().st_size for p in self.datei.parent.glob(DATEI + "*") if p.is_file())
        try:
            con = self.verbinde()
        except IndexFehler as e:
            info["defekt"] = str(e)
            return info
        try:
            info["nodes"] = con.execute("SELECT count(*) FROM nodes WHERE kein_node=0").fetchone()[0]
            info["kanten"] = con.execute("SELECT count(*) FROM kanten").fetchone()[0]
            info["verdeckt"] = con.execute("SELECT count(*) FROM nodes WHERE verdeckt=1").fetchone()[0]
            for k in ("gebaut_am", "wurzeln"):
                z = con.execute("SELECT value FROM meta WHERE key=?", (k,)).fetchone()
                info[k] = z["value"] if z else None
        except sqlite3.Error as e:
            info["defekt"] = f"{type(e).__name__}: {e}"
        finally:
            con.close()
        try:
            info["abweichung"] = self.aktualisiere(nur_pruefen=True)
        except IndexFehler as e:
            info["defekt"] = str(e)
        return info

    def loesche(self) -> bool:
        """Entfernt Index, WAL- und SHM-Datei (und den leeren Ordner). Die Dateien bleiben unberührt."""
        weg = False
        for p in self.datei.parent.glob(DATEI + "*"):
            try:
                p.unlink()
                weg = True
            except OSError as e:
                raise IndexFehler(f"{p.name} nicht löschbar: {e}") from e
        try:
            self.datei.parent.rmdir()
        except OSError:
            pass
        return weg

    def neu_bauen(self, frist_s: float | None = None) -> dict[str, Any]:
        self.loesche()
        return self.aktualisiere(frist_s=frist_s)

    def pruefe(self) -> list[str]:
        """Abweichungen zwischen Index und Dateien. Leer = übereinstimmend."""
        try:
            erg = self.aktualisiere(nur_pruefen=True)
            con = self.verbinde()
        except IndexFehler as e:
            return [f"Index nicht benutzbar: {e}"]
        try:
            nodes = con.execute("SELECT count(*) FROM nodes WHERE kein_node=0").fetchone()[0]
            fts = con.execute("SELECT count(*) FROM fts").fetchone()[0]
        except sqlite3.Error as e:
            return [f"Index nicht lesbar: {e}"]
        finally:
            con.close()
        befunde = []
        if erg["wurzeln_geaendert"]:
            befunde.append("die Wurzeln (BRAIN_ROOT/BRAIN_ROOTS) weichen vom Index ab")
        for art, text in (("neu", "Dateien fehlen im Index"), ("geaendert", "Dateien sind neuer als ihre Zeile"),
                          ("entfernt", "Zeilen ohne Datei")):
            if erg[art]:
                befunde.append(f"{erg[art]} {text}")
        if nodes != fts:
            befunde.append(f"{nodes} Nodes, aber {fts} FTS-Zeilen")
        return befunde


# --- Graph auf dem Index -----------------------------------------------------------------------

class IndexGraph:
    """Dieselbe Schnittstelle wie `BrainGraph` (`ok`, `count`, `get`, `search`, `neighbors`,
    `terms`), aber die Suche fragt FTS5 und bewertet nur die Vorauswahl."""

    terms = staticmethod(BrainGraph.terms)

    def __init__(self, index: BrainIndex, con: sqlite3.Connection):
        self.wurzeln = index.wurzeln
        self._con = con
        self.unvollstaendig = False
        self.gefundene_begriffe: set[str] = set()
        # Ein Node je Zeile, solange der Graph lebt: `waehle_treffer` erkennt Doppelte an der
        # Objektidentität (wie in `BrainGraph`, wo jeder Node genau einmal existiert).
        self._cache: dict[int, Node] = {}
        self._anzahl = con.execute("SELECT count(*) FROM nodes WHERE kein_node=0 AND verdeckt=0").fetchone()[0]

    @property
    def root(self) -> Path:
        return self.wurzeln[0]

    @contextlib.contextmanager
    def _lesen(self):
        """Ein Lesevorgang über mehrere Anweisungen sieht EINEN Stand der Datenbank (WAL):
        Schreibt gleichzeitig ein anderer Prozess, fehlen einer Zeile nicht plötzlich ihre Kanten."""
        if self._con.in_transaction:
            yield
            return
        self._con.execute("BEGIN")
        try:
            yield
        finally:
            try:
                self._con.execute("COMMIT")
            except sqlite3.Error:
                pass

    def ok(self) -> bool:
        return self._anzahl > 0

    def count(self) -> int:
        return self._anzahl

    def close(self) -> None:
        try:
            self._con.close()
        except sqlite3.Error:
            pass

    def _node(self, r: sqlite3.Row, links: list[str] | None = None) -> Node:
        gemerkt = self._cache.get(r["id"])
        if gemerkt is not None:
            if links and not gemerkt.links:
                gemerkt.links = links
            return gemerkt
        wurzel = self.wurzeln[r["wurzel_nr"]]
        n = Node(
            slug=r["slug"], name=r["name"], title=r["titel"], description=r["beschreibung"],
            node_type=r["typ"], tags=json.loads(r["tags"]), timestamp=r["datum"],
            path=wurzel / r["pfad"], root=wurzel, eigene=(r["wurzel_nr"] == 0), links=links or [],
            valid_from=r["valid_from"], review_after=r["review_after"], invalid_at=r["invalid_at"],
            superseded_by=r["superseded_by"], asserted_by=r["asserted_by"],
            sources=json.loads(r["quellen"]), reviewed_by=r["reviewed_by"], reviewed_at=r["reviewed_at"],
            ungueltige_felder=json.loads(r["ungueltig"]))
        self._cache[r["id"]] = n
        return n

    def _links(self, ids: list[int]) -> dict[int, list[str]]:
        aus: dict[int, list[str]] = {i: [] for i in ids}
        for i in range(0, len(ids), 500):
            teil = ids[i:i + 500]
            marken = ",".join("?" * len(teil))
            for von, nach in self._con.execute(
                    f"SELECT von, nach FROM kanten WHERE von IN ({marken}) ORDER BY rowid", teil):
                aus[von].append(nach)
        return aus

    def nodes(self) -> list[Node]:
        with self._lesen():
            return self._nodes()

    def get(self, slug: str) -> Node | None:
        with self._lesen():
            return self._get(slug)

    def eingehend(self, slug: str, limit: int = 20) -> list[Node]:
        """Nodes, die auf `slug` verlinken (Rückwärtskanten); nur der Index kann das billig."""
        with self._lesen():
            return self._eingehend(slug, limit)

    def neueste(self, limit: int = 10) -> list[Node]:
        """Die zuletzt geänderten Nodes (Änderungszeit der Datei)."""
        with self._lesen():
            return self._neueste(limit)

    def faellige(self, heute: str) -> list[Node]:
        """Nodes mit `review_after` oder `invalid_at` am Stichtag oder davor."""
        with self._lesen():
            return self._faellige(heute)

    def search(self, query: str, limit: int = 5, heute: str | None = None,
               nur_gueltig: bool = False) -> list[Node]:
        with self._lesen():
            return self._search(query, limit, heute, nur_gueltig)


    def _nodes(self) -> list[Node]:
        zeilen = self._con.execute("SELECT * FROM nodes WHERE kein_node=0 AND verdeckt=0 "
                                   "ORDER BY wurzel_nr, pfad").fetchall()
        links = self._links([r["id"] for r in zeilen])
        return [self._node(r, links[r["id"]]) for r in zeilen]

    def _get(self, slug: str) -> Node | None:
        k = norm(slug)
        for spalte in ("slugnorm", "namenorm"):
            r = self._con.execute(
                f"SELECT * FROM nodes WHERE {spalte}=? AND kein_node=0 AND verdeckt=0 "
                "ORDER BY wurzel_nr, id LIMIT 1", (k,)).fetchone()
            if r is not None:
                return self._node(r, self._links([r["id"]])[r["id"]])
        return None

    def neighbors(self, node: Node, limit: int = 4) -> list[Node]:
        out, gesehen = [], {(node.root, node.path)}
        for ziel in node.links:
            nachbar = self.get(ziel)
            if nachbar and (nachbar.root, nachbar.path) not in gesehen:
                gesehen.add((nachbar.root, nachbar.path))
                out.append(nachbar)
            if len(out) >= limit:
                break
        return out

    def _neueste(self, limit: int = 10) -> list[Node]:
        """Die zuletzt geänderten Nodes (Änderungszeit der Datei)."""
        zeilen = self._con.execute("SELECT * FROM nodes WHERE kein_node=0 AND verdeckt=0 "
                                   "ORDER BY mtime DESC, id DESC LIMIT ?", (limit,)).fetchall()
        return [self._node(r) for r in zeilen]

    def _faellige(self, heute: str) -> list[Node]:
        """Nodes mit `review_after` oder `invalid_at` am Stichtag oder davor."""
        zeilen = self._con.execute(
            "SELECT * FROM nodes WHERE kein_node=0 AND verdeckt=0 AND "
            "((review_after != '' AND review_after <= ?) OR (invalid_at != '' AND invalid_at <= ?)) "
            "ORDER BY wurzel_nr, pfad", (heute, heute)).fetchall()
        return [self._node(r) for r in zeilen]

    def statistik(self) -> dict[str, Any]:
        z = self._con.execute
        return {
            "nodes": self._anzahl,
            "typen": {r[0]: r[1] for r in z("SELECT typ, count(*) FROM nodes WHERE kein_node=0 AND verdeckt=0 "
                                            "GROUP BY typ ORDER BY typ")},
            "kanten": z("SELECT count(*) FROM kanten k JOIN nodes n ON n.id=k.von WHERE n.verdeckt=0").fetchone()[0],
            "abgeloest": z("SELECT count(*) FROM nodes WHERE kein_node=0 AND verdeckt=0 AND superseded_by != ''").fetchone()[0],
        }

    def _eingehend(self, slug: str, limit: int = 20) -> list[Node]:
        """Nodes, die auf `slug` verlinken (Rückwärtskanten); nur der Index kann das billig."""
        zeilen = self._con.execute(
            "SELECT n.* FROM kanten k JOIN nodes n ON n.id = k.von WHERE k.nach=? AND n.verdeckt=0 "
            "ORDER BY n.wurzel_nr, n.pfad LIMIT ?", (norm(slug), limit)).fetchall()
        return [self._node(r) for r in zeilen]

    @staticmethod
    def _match(suchbegriffe: set[str]) -> str:
        """FTS5-Anfrage: kurze Begriffe nur in Titel und Tags, lange überall. Teiltreffer der
        Dateisuche (`gewicht`): ein Wort, das mit dem Begriff BEGINNT, findet das Präfix `"begriff" *`;
        ein Wort, mit dem der Begriff beginnt (`sicherungen` findet `sicherung`), findet jeder
        Wortanfang des Begriffs ab fünf Zeichen als ganzes Wort."""
        teile = []
        for t in sorted(suchbegriffe):
            if len(t) <= 2 or t.isdigit():
                teile.append(f'{{titel tags}} : "{t}"')
                continue
            teile.append(f'"{t}" *')
            for k in range(brain_graph.TEIL_MIN, len(t)):
                teile.append(f'"{t[:k]}"')
        return " OR ".join(teile)

    def _search(self, query: str, limit: int = 5, heute: str | None = None,
               nur_gueltig: bool = False) -> list[Node]:
        """Dieselbe Rangfolge wie `BrainGraph.search`: FTS5 liefert alle Nodes, die irgendeinen
        Begriff treffen (mit Teiltreffern), bewertet wird mit derselben Funktion (`gewicht`,
        `bewerte`) aus den gespeicherten, gefalteten Feldern. Nur wenn mehr als `KANDIDATEN` Nodes
        treffen, entscheidet bm25, welche in die Rangfolge kommen."""
        suchbegriffe = self.terms(query)
        self.gefundene_begriffe = set()
        if not suchbegriffe:
            return []
        heute = heute or heute_iso()
        try:
            zeilen = self._con.execute(
                "SELECT n.id, n.slug, n.typ, n.datum, n.wurzel_nr, n.valid_from, n.review_after, "
                "n.invalid_at, n.superseded_by, fts.titel AS f_titel, fts.beschreibung AS f_beschr, "
                "fts.tags AS f_tags, fts.text AS f_text FROM fts JOIN nodes n ON n.id = fts.rowid "
                "WHERE fts MATCH ? AND n.verdeckt = 0 AND n.kein_node = 0 "
                f"ORDER BY bm25(fts, {BM25[0]}, {BM25[1]}, {BM25[2]}, {BM25[3]}) LIMIT ?",
                (self._match(suchbegriffe), KANDIDATEN)).fetchall()
        except sqlite3.Error as e:
            raise IndexFehler(f"{type(e).__name__}: {e}") from e
        if not zeilen:
            return []
        staemme = {t: {t[:i] for i in range(TEIL_MIN, len(t))} for t in suchbegriffe}
        # Für die Rangfolge genügen leichte Nodes; die vollen werden erst für die Treffer gebaut.
        leicht: dict[int, Node] = {}
        pro_begriff: dict[str, list[tuple[Node, float]]] = {}
        for r in zeilen:
            n = Node(slug=r["slug"], name="", title="", description="", node_type=r["typ"], tags=[],
                     timestamp=r["datum"], path=Path("."), root=Path("."), eigene=(r["wurzel_nr"] == 0),
                     valid_from=r["valid_from"], review_after=r["review_after"], invalid_at=r["invalid_at"],
                     superseded_by=r["superseded_by"])
            leicht[id(n)] = r
            stark = _woerter(f"{r['f_titel']} {r['f_tags']}")
            schwach = _woerter(r["f_beschr"])
            body = _woerter(r["f_text"])
            stark_s, schwach_s = " " + " ".join(stark), " " + " ".join(schwach)
            for t in suchbegriffe:
                w = gewicht_schnell(t, stark, schwach, body, stark_s, schwach_s, staemme[t])
                if w:
                    pro_begriff.setdefault(t, []).append((n, w))
        if not pro_begriff:
            return []
        self.gefundene_begriffe = set(pro_begriff)
        df = None
        if len(zeilen) >= KANDIDATEN:
            # Vorauswahl abgeschnitten: Die Seltenheit je Begriff aus dem ganzen Index zählen,
            # sonst wirkte jeder Begriff seltener, als er ist.
            df = {}
            for t in pro_begriff:
                try:
                    df[t] = self._con.execute(
                        "SELECT count(*) FROM fts JOIN nodes n ON n.id = fts.rowid "
                        "WHERE fts MATCH ? AND n.verdeckt=0 AND n.kein_node=0",
                        (self._match({t}),)).fetchone()[0]
                except sqlite3.Error:
                    df[t] = len(pro_begriff[t])
        beste = bewerte(pro_begriff, self._anzahl, len(suchbegriffe), heute, nur_gueltig, limit, df)
        ids = [leicht[id(n)]["id"] for n in beste]
        links = self._links(ids)
        voll = {r["id"]: r for r in self._con.execute(
            f"SELECT * FROM nodes WHERE id IN ({','.join('?' * len(ids))})", ids)} if ids else {}
        out = []
        for i in ids:
            node = self._node(voll[i], links[i])
            node.body = leicht_text(leicht, i)
            out.append(node)
        return out


def leicht_text(zeilen: dict[int, sqlite3.Row], nr: int) -> str:
    for r in zeilen.values():
        if r["id"] == nr:
            return r["f_text"]
    return ""


# --- Zugang für Hook und Skripte ------------------------------------------------------------------

KINDVARIABLE = "BRAIN_KIT_INDEX"


def index_aus() -> bool:
    return os.environ.get(KINDVARIABLE, "").strip().lower() in ("aus", "0", "nein", "off", "false")


def lade_graph(wurzeln: list[Path], frist_s: float | None = None, ordner: Path | str | None = None,
               aktualisieren_s: float = 2.0):
    """(Graph, Info). Benutzt den Index, wenn er existiert und frisch ist (oder sich innerhalb
    von `aktualisieren_s` frisch machen lässt); sonst die Dateisuche. `Info["suche"]` ist
    `index` oder `dateien`, bei einem Rückfall nennt `Info["rueckfall"]` den Grund.

    Es wird nie ein Index angelegt: Das tun `scripts/brain_index.py` und `/index`."""
    info: dict[str, Any] = {"suche": "dateien"}
    if not wurzeln:
        return BrainGraph(wurzeln, frist_s=frist_s), info
    if index_aus():
        info["rueckfall"] = "BRAIN_KIT_INDEX=aus"
        return BrainGraph(wurzeln, frist_s=frist_s), info
    idx = BrainIndex(wurzeln, ordner)
    if not idx.datei.is_file():
        return BrainGraph(wurzeln, frist_s=frist_s), info
    try:
        erg = idx.aktualisiere(frist_s=aktualisieren_s, busy_ms=800, wurzeln_umbauen=False)
        if not erg["vollstaendig"]:
            raise IndexFehler("Index nicht frisch (Aktualisierung nicht rechtzeitig fertig)")
        con = idx.verbinde(busy_ms=800)
        graph = IndexGraph(idx, con)
        info.update(suche="index", neu=erg["neu"] + erg["geaendert"], entfernt=erg["entfernt"])
        return graph, info
    except (IndexFehler, sqlite3.Error, OSError, ValueError) as e:
        info["rueckfall"] = str(e)[:200]
        return BrainGraph(wurzeln, frist_s=frist_s), info


def main(argv: list[str]) -> int:  # pragma: no cover - Hilfsaufruf: `python index.py <wurzel>`
    wurzeln = [Path(a) for a in argv] or [Path(os.environ.get("BRAIN_ROOT", "."))]
    print(json.dumps(BrainIndex(wurzeln).status(), indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main(sys.argv[1:]))

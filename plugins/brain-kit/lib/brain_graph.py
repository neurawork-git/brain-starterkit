"""Leser und lexikalische Suche über den Wissensgraphen — nur Standardbibliothek.

Der Graph ist ein Ordner voller Markdown-Dateien; ein paar hundert kleine Dateien
liest man bei Bedarf in Sekundenbruchteilen, ohne Datenbank und ohne Embeddings.
Gelesen werden beide Kopfformen: die flache der Konvention dieses Kits und das
verschachtelte native Format von Claude Code (`metadata:`, `timestamp`).

Mehrere Wurzeln sind möglich. Die erste ist die eigene, alle weiteren sind
Team-Bestände und werden nur gelesen. Trägt ein Node in zwei Wurzeln denselben
Slug, gewinnt die frühere Wurzel.
"""
from __future__ import annotations

import math
import re
import time
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

import nodekopf

# Füllwörter, die in fast jedem deutschen oder englischen Prompt stehen. Ohne diese
# Liste gewinnt der Node, der zufällig "was", "wie" und "wird" in seiner Beschreibung
# hat, gegen den, der das eigentliche Thema trifft.
_STOP_ROH = frozenset("""
aber alle allem allen aller alles als also andere anderen auch auf aus bei beim bin bist
bitte dann das dass dem den denn der deren des dessen die dies diese diesem diesen dieser
dieses doch dort durch ein eine einem einen einer eines etwa etwas fuer für ganz gar gegen
gibt hab habe haben hast hat hatte hier ich ihm ihn ihr ihre ihren immer ist jede jeden
jeder jetzt kann kannst koennen können machen macht man mehr mein meine mit muss muessen
müssen nach nicht noch nun nur ob oder ohne schon sehe sehen sehr sein seine seit sich sie
sind soll sollen sonst ueber über und uns unser unsere vom von vor waere wäre war waren was
weil welche wenn wer werden wie wieder will willst wir wird wirst wobei wohin wollen worden
wurde wurden zum zur zwar
weiter genau mach mal mir kurz einfach keine eigentlich warum dazu dir doch also okay ok
jo ja nee nein gut super klar danke bitte mach machs lass los weiss weiß kannst sag sage
so zu im am an es um da ab er du ob wo
about above after all and any are because been before being both but can cannot did does
doing done each few for from get gets got had has have how into its just like made make
many more most much must not now off once only other our out over own same see should some
such than that the their them then there these they this those through too under until use
used using very was way were what when where which while who why will with would you your
""".split())

# Wie viel Fließtext je Node in den Index geht. Der Anfang eines Nodes trägt die
# Aussage; weiter unten stehen Belege und Randnotizen, die als Suchfläche mehr
# Rauschen als Signal sind.
BODY_CHARS = 1200

# Feldgewichte: Titel/Slug/Tags sind kuratierte Suchbegriffe, die Beschreibung ist ein
# Satz Prosa, der Body ist Rohtext.
W_STRONG, W_DESC, W_BODY = 3.0, 1.0, 0.4

# Dämpfung nach Typ. Ein Tageslog trifft viele Begriffe, ist aber unverdichtet fast nie
# die Antwort. Ein `entity`-Node ist eine Nabe für die Orientierung; auf eine konkrete
# Frage antwortet der spezifische Claim besser als der Überblick.
TYPE_MALUS = {"source": 0.5, "entity": 0.55}

# Abgelaufen, abgelöst oder noch nicht gültig: bleibt auffindbar (`search` ohne
# `nur_gueltig`), steht aber hinter JEDEM gültigen Treffer, egal wie stark. Der Hook
# spielt solche Nodes gar nicht ein (siehe `inject.py`). Gelöscht wird nie etwas.

# Teiltreffer ("Sicherungen" findet "sicherung") zählen schwächer als ein ganzes Wort.
W_TEIL = 0.5
TEIL_MIN = 5

_SPLIT = re.compile(r"[\W_]+")
_WIKILINK = re.compile(r"\[\[([^\]|#]+?)(?:#[^\]|]*)?(?:\|[^\]]+)?\]\]")
_ISO = re.compile(r"^\d{4}-\d{2}-\d{2}")


def falte(text: str) -> str:
    """Vergleichsform für die Suche: NFC, klein, Umlaute und ß ausgeschrieben.

    Slugs sind ASCII (`...-loeschen`), Prompts tragen echte Umlaute, und ein Prompt aus
    manchen Quellen kommt zerlegt (NFD). Beide Seiten gehen durch diese Funktion.
    """
    text = unicodedata.normalize("NFC", text).lower()
    return (text.replace("ä", "ae").replace("ö", "oe").replace("ü", "ue").replace("ß", "ss"))


_STOP = frozenset(falte(w) for w in _STOP_ROH)


def _tokens(text: str) -> set[str]:
    return set(_SPLIT.split(falte(text)))


def norm(raw: str) -> str:
    """Vergleichsschlüssel für Slug und Linkziel: letztes Pfadsegment, klein.

    Bindestrich und Unterstrich gelten als dasselbe Zeichen; Dateien heißen oft
    `feedback_x.md`, Links im Text `[[feedback-x]]`.
    """
    return raw.strip().split("/")[-1].strip().lower().replace("-", "_")


def iso_datum(wert: Any) -> str:
    """`2026-01-01` aus einem Wert, sonst leer. Ungültiges zählt als nicht gesetzt; ob eine
    Angabe ÜBERHAUPT da war, steht in `Node.ungueltige_felder` und in der Meldung von `check.py`."""
    m = _ISO.match(str(wert or "").strip())
    if not m:
        return ""
    try:
        datetime.strptime(m.group(0), "%Y-%m-%d")
    except ValueError:
        return ""
    return m.group(0)


def datumsfeld(wert: Any) -> str:
    """Wie `iso_datum`, aber streng: das Feld besteht aus genau `JJJJ-MM-TT` (so prüft es auch
    `check.py`). `2026-01-01T10:00` oder `2026-1-5` sind kein Datum und zählen als nicht gesetzt."""
    text = str(wert or "").strip()
    return text if len(text) == 10 and iso_datum(text) == text else ""


def heute_iso() -> str:
    return datetime.now().strftime("%Y-%m-%d")


@dataclass
class Node:
    slug: str
    name: str
    title: str
    description: str
    node_type: str
    tags: list[str]
    timestamp: str
    path: Path
    root: Path
    eigene: bool = True
    links: list[str] = field(default_factory=list)
    body: str = ""
    valid_from: str = ""
    review_after: str = ""
    invalid_at: str = ""
    superseded_by: str = ""
    asserted_by: str = ""
    sources: list[str] = field(default_factory=list)
    reviewed_by: str = ""
    reviewed_at: str = ""
    # Datumsfelder mit Inhalt, der kein Datum (JJJJ-MM-TT) ist: gelten als nicht gesetzt, sind
    # aber ein Fehler im Kopf, den `check.py` meldet und die Trefferzeile nennt.
    ungueltige_felder: list[str] = field(default_factory=list)

    @property
    def sunset(self) -> str:
        """Älterer Name von `invalid_at`."""
        return self.invalid_at

    def gueltig(self, heute: str | None = None) -> bool:
        return not self.zustaende(heute)[1]

    def geprueft(self) -> bool:
        """Menschliche Prüfung, die nicht älter ist als die letzte Änderung des Nodes."""
        return nodekopf.pruefung_gilt(self.reviewed_by, self.reviewed_at, self.timestamp)[0]

    def zustaende(self, heute: str | None = None) -> tuple[list[str], bool]:
        """(Hinweise, herabzustufen?). Prüfung fällig ist nur ein Hinweis."""
        heute = heute or heute_iso()
        hinweise: list[str] = []
        herab = False
        if self.superseded_by:
            hinweise.append(f"abgelöst durch {self.superseded_by}")
            herab = True
        if self.invalid_at and self.invalid_at <= heute:
            hinweise.append(f"abgelaufen seit {self.invalid_at}")
            herab = True
        if self.valid_from and self.valid_from > heute:
            hinweise.append(f"gilt erst ab {self.valid_from}")
            herab = True
        if self.review_after and self.review_after <= heute:
            hinweise.append(f"Prüfung fällig seit {self.review_after}")
        return hinweise, herab

    def wurzelname(self) -> str:
        """Eindeutiger als der Ordnername allein: zwei Team-Wurzeln heißen oft beide `brain`."""
        return f"{self.root.parent.name}/{self.root.name}" if self.root.parent.name else self.root.name

    def line(self, heute: str | None = None) -> str:
        desc = (self.description or self.title or "").strip().replace("\n", " ")
        if len(desc) > 160:
            desc = desc[:157] + "…"
        zeile = f"[{self.node_type}] {self.slug} — {desc}"
        hinweise, _ = self.zustaende(heute)
        if self.ungueltige_felder:
            hinweise = [*hinweise, "kein Datum in " + ", ".join(self.ungueltige_felder)]
        if hinweise:
            zeile += f" ({'; '.join(hinweise)})"
        if not self.eigene:
            wer = f" · {self.asserted_by}" if self.asserted_by else ""
            stand = " · geprüft" if self.geprueft() else " · ungeprüft"
            zeile += f" [Team: {self.wurzelname()}{wer}{stand}]"
        return zeile


def parse_node(path: Path, root: Path, eigene: bool = True) -> Node | None:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    felder, body = nodekopf.parse(text)
    if not felder:
        return None
    f = nodekopf.feld
    links, gesehen = [], set()
    for ziel in _WIKILINK.findall(body):
        s = norm(ziel)
        if s and s not in gesehen:
            gesehen.add(s)
            links.append(s)
    typ = str(f(felder, "type") or f(felder, "node_type") or "note").strip().lower() or "note"
    ungueltig = [name for name in DATUMSFELDER
                 if str(f(felder, name) or "").strip() and not datumsfeld(f(felder, name))]
    return Node(
        slug=path.stem,
        name=str(felder.get("name") or path.stem),
        title=str(f(felder, "title") or felder.get("name") or path.stem),
        description=str(felder.get("description") or ""),
        node_type=typ,
        tags=nodekopf.als_liste(f(felder, "tags")),
        timestamp=str(f(felder, "modified", "date", "timestamp") or ""),
        path=path, root=root, eigene=eigene, links=links,
        body=" ".join(body.split())[:BODY_CHARS].lower(),
        valid_from=datumsfeld(f(felder, "valid_from")),
        review_after=datumsfeld(f(felder, "review_after")),
        invalid_at=datumsfeld(f(felder, "invalid_at", "sunset")),
        superseded_by=str(f(felder, "superseded_by") or "").strip(),
        asserted_by=str(f(felder, "asserted_by") or "").strip(),
        sources=nodekopf.als_liste(f(felder, "sources")),
        reviewed_by=str(f(felder, "reviewed_by") or "").strip(),
        reviewed_at=datumsfeld(f(felder, "reviewed_at")),
        ungueltige_felder=ungueltig,
    )


# Felder, die ein Datum JJJJ-MM-TT tragen müssen (dieselbe Liste wie in `vault/check.py`).
DATUMSFELDER = ("valid_from", "review_after", "invalid_at", "sunset", "reviewed_at")
INDEXDATEIEN = ("MEMORY.md", "INDEX.md")


def knoten_dateien(root: Path):
    """Alle Node-Dateien einer Wurzel: ohne Punktordner, `_`-Ordner (`_vorschlaege/`),
    `_`-Dateien, Vorlagen und die Indexdateien `MEMORY.md` und `INDEX.md`."""
    for pfad in sorted(root.rglob("*.md")):
        teile = pfad.relative_to(root).parts
        if any(t.startswith(".") for t in teile) or any(t.startswith("_") for t in teile[:-1]):
            continue
        if "templates" in teile[:-1] or pfad.name.startswith("_") or pfad.name in INDEXDATEIEN:
            continue
        yield pfad


MAX_BEGRIFFE = 40
MAX_BEGRIFF_LAENGE = 64
MAX_ZEILENLAENGE = 4000  # mehr einer einzelnen Zeile wird nicht zerlegt
KURZER_ABSATZ = 15  # Zeilen; darunter gilt ein Absatz als Text des Nutzers, nicht als eingefügtes Material
RANDZEILEN = 4
LANGE_ZEILE = 300
_LOGZEILE = re.compile(
    r"\d{4}-\d\d-\d\d[T ]\d\d:\d\d|\b\d\d:\d\d:\d\d\b|^\s*\[?(?:ERROR|WARN(?:ING)?|INFO|DEBUG|TRACE|FATAL)\b"
    r"|^\s*(?:Traceback|at\s+\S+\(|File \")|^\s*\S+\s+\S+\[\d+\]:")


def _zeilen_nach_vorrang(prompt: str) -> list[str]:
    """Die nicht leeren Zeilen eines Prompts in der Reihenfolge, in der ihre Begriffe zählen.

    Stufe 0: Zeilen in kurzen Absätzen. Stufe 1: die ersten und letzten Zeilen langer Absätze.
    Stufe 2: Codezäune, Logzeilen und sehr lange Zeilen in kurzen Absätzen. Stufe 3: der Rest langer
    Absätze. Innerhalb einer Stufe zuerst, was näher an Anfang oder Ende des Prompts steht."""
    zeilen = prompt.splitlines()
    gesamt = len(zeilen)
    im_zaun = False
    markiert: set[int] = set()  # Zeilen von Codezäunen (samt Zaunzeilen)
    for i, z in enumerate(zeilen):
        if z.lstrip().startswith(("```", "~~~")):
            im_zaun = not im_zaun
            markiert.add(i)
        elif im_zaun:
            markiert.add(i)
    # Absätze: durch Leerzeilen getrennt, und ein Codezaun beginnt und beendet immer einen Absatz.
    absaetze: list[list[int]] = []
    aktuell: list[int] = []
    for i, z in enumerate(zeilen):
        if not z.strip() or (aktuell and (aktuell[-1] in markiert) != (i in markiert)):
            if aktuell:
                absaetze.append(aktuell)
            aktuell = []
        if z.strip():
            aktuell.append(i)
    if aktuell:
        absaetze.append(aktuell)
    rang: list[tuple[int, int, int, int]] = []
    for ab in absaetze:
        kurz = len(ab) < KURZER_ABSATZ
        for pos, i in enumerate(ab):
            z = zeilen[i]
            eingefuegt = i in markiert or len(z) > LANGE_ZEILE or bool(_LOGZEILE.search(z[:200]))
            if eingefuegt:
                stufe = 2 if kurz else 3
            elif kurz:
                stufe = 0
            else:
                stufe = 1 if pos < RANDZEILEN or pos >= len(ab) - RANDZEILEN else 3
            rang.append((stufe, min(i, gesamt - 1 - i), -i, i))
    rang.sort()
    return [zeilen[i] for _, _, _, i in rang]


class BrainGraph:
    def __init__(self, wurzeln: Path | str | list[Path | str], frist_s: float | None = None):
        """`frist_s`: Zeitbudget für das Lesen. Ist es verbraucht, bleibt der Graph
        unvollständig (`unvollstaendig`), statt den Hook in sein Zeitlimit laufen zu lassen,
        wo ein Abbruch weder Treffer noch Protokollzeile hinterließe."""
        if isinstance(wurzeln, (str, Path)):
            wurzeln = [wurzeln]
        self.wurzeln = [Path(w) for w in wurzeln]
        self._nodes: list[Node] = []
        self._alias: dict[str, Node] = {}
        self._index: dict[int, tuple[set[str], set[str], set[str]]] = {}
        self.unvollstaendig = False
        self.gefundene_begriffe: set[str] = set()
        self._load(frist_s)

    @property
    def root(self) -> Path:
        return self.wurzeln[0]

    def _load(self, frist_s: float | None) -> None:
        ende = time.perf_counter() + frist_s if frist_s is not None else None
        belegt: dict[str, int] = {}
        for nr, wurzel in enumerate(self.wurzeln):
            if not wurzel.is_dir():
                continue
            for pfad in knoten_dateien(wurzel):
                if ende is not None and time.perf_counter() > ende:
                    self.unvollstaendig = True
                    return
                # Die frühere WURZEL gewinnt. Zwei Dateien gleichen Namens in derselben
                # Wurzel (claims/x.md, projects/x.md) sind dagegen zwei Nodes, nicht einer.
                if belegt.get(norm(pfad.stem), nr) < nr:
                    continue
                node = parse_node(pfad, wurzel, eigene=(nr == 0))
                if node is None:
                    continue
                belegt.setdefault(norm(node.slug), nr)
                self._nodes.append(node)
                self._index[id(node)] = (
                    _tokens(f"{node.title} {node.slug} {' '.join(node.tags)}"),
                    _tokens(node.description),
                    _tokens(node.body),
                )
                self._alias.setdefault(norm(node.slug), node)
                self._alias.setdefault(norm(node.name), node)

    def ok(self) -> bool:
        return bool(self._nodes)

    def count(self) -> int:
        return len(self._nodes)

    def nodes(self) -> list[Node]:
        return list(self._nodes)

    def get(self, slug: str) -> Node | None:
        return self._alias.get(norm(slug))

    @staticmethod
    def terms(query: str) -> set[str]:
        """Suchbegriffe eines Prompts — eine Stelle, damit Suche und Protokoll
        garantiert dieselbe Zerlegung sehen. Gefaltet (Umlaute, NFC), ohne Füllwörter.

        Kurze Begriffe (KI, DB, S3) und dreistellige Zahlen (404, 5432) bleiben erhalten;
        `search` lässt sie nur gelten, wenn sie in Titel, Slug oder Tags stehen.

        Begrenzt: höchstens `MAX_BEGRIFFE` Begriffe, Wörter über `MAX_BEGRIFF_LAENGE` Zeichen
        (Hex-Dumps, Base64) zählen nicht. Sonst sprengt ein eingefügtes Log das Zeitlimit des Hooks.
        Welche Begriffe bleiben, entscheidet nicht die Position allein: kurze Absätze (die Frage, egal
        ob vor, nach oder zwischen eingefügtem Material) und die Randzeilen langer Absätze kommen
        zuerst, Codezäune, Logzeilen und sehr lange Zeilen zuletzt (`_zeilen_nach_vorrang`).
        """
        ergebnis: set[str] = set()
        for zeile in _zeilen_nach_vorrang(query):
            for t in _SPLIT.split(falte(zeile[:MAX_ZEILENLAENGE])):
                if not t or t in _STOP or len(t) > MAX_BEGRIFF_LAENGE:
                    continue
                if t.isdigit():
                    if len(t) < 3:
                        continue
                elif len(t) < 2:
                    continue
                ergebnis.add(t)
                if len(ergebnis) >= MAX_BEGRIFFE:
                    return ergebnis
        return ergebnis

    @staticmethod
    def _kurz(t: str) -> bool:
        return len(t) <= 2 or t.isdigit()

    def search(self, query: str, limit: int = 5, heute: str | None = None,
               nur_gueltig: bool = False) -> list[Node]:
        """Gewichtete lexikalische Suche über Titel, Slug, Tags, Beschreibung, Body.

          - Wortgrenzen statt Teilstring: 'ich' trifft nicht 'gleich'.
          - Feldgewicht: Titel/Slug/Tags dreifach, Beschreibung einfach, Body schwach.
          - Seltenheit (IDF): ein Begriff, der in der Hälfte aller Nodes steht, trennt
            nichts; einer in dreien trägt die Anfrage.
          - Deckung: wer mehr der gesuchten Begriffe trifft, gewinnt.
          - Mindestgüte: Ein einziger Begriff im Fließtext genügt nicht.
          - Gültigkeit: Abgelaufenes, Abgelöstes und Künftiges steht nach allen gültigen
            Treffern (`nur_gueltig=True` lässt es ganz weg).
        Bei Gleichstand entscheidet die eigene Wurzel, dann der neuere Node (ein Node ohne Datum
        steht nach allen datierten), dann der Slug.
        """
        suchbegriffe = self.terms(query)
        self.gefundene_begriffe = set()
        if not suchbegriffe:
            return []
        heute = heute or heute_iso()

        pro_begriff: dict[str, list[tuple[Node, float]]] = {}
        for n in self._nodes:
            stark, schwach, body = self._index[id(n)]
            for t in suchbegriffe:
                w = gewicht(t, stark, schwach, body)
                if w:
                    pro_begriff.setdefault(t, []).append((n, w))
        if not pro_begriff:
            return []
        self.gefundene_begriffe = set(pro_begriff)

        return bewerte(pro_begriff, len(self._nodes), len(suchbegriffe), heute, nur_gueltig, limit)

    def neighbors(self, node: Node, limit: int = 4) -> list[Node]:
        out, gesehen = [], {id(node)}
        for ziel in node.links:
            nachbar = self._alias.get(ziel)
            if nachbar and id(nachbar) not in gesehen:
                gesehen.add(id(nachbar))
                out.append(nachbar)
            if len(out) >= limit:
                break
        return out


def gewicht(t: str, stark: set[str], schwach: set[str], body: set[str]) -> float:
    """Gewicht eines Suchbegriffs für einen Node (0.0: trifft nicht). Eine Stelle für die
    Dateisuche und die Suche über den Index (`index.py`), damit beide gleich zählen."""
    kurz = len(t) <= 2 or t.isdigit()
    if t in stark:
        return W_STRONG
    if kurz:
        return 0.0
    if t in schwach:
        return W_DESC
    if t in body:
        return W_BODY
    if len(t) >= TEIL_MIN and any(
            len(k) >= TEIL_MIN and (k.startswith(t) or t.startswith(k)) for k in stark):
        return W_STRONG * W_TEIL
    if len(t) >= TEIL_MIN and any(
            len(k) >= TEIL_MIN and (k.startswith(t) or t.startswith(k)) for k in schwach):
        return W_DESC * W_TEIL
    return 0.0


def bewerte(pro_begriff: dict[str, list[tuple[Node, float]]], gesamt: int, n_begriffe: int,
            heute: str, nur_gueltig: bool, limit: int, df: dict[str, int] | None = None) -> list[Node]:
    """Rangfolge aus den Treffern je Begriff: Seltenheit (IDF), Deckung, Mindestgüte, Gültigkeit,
    Typ-Malus; bei Gleichstand eigene Wurzel, neuerer Node, Slug. `df`: bei der Suche über den
    Index die Zahl ALLER Nodes je Begriff, wenn die Vorauswahl nur einen Teil davon enthält."""
    gesamt = max(gesamt, 1)
    punkte: dict[int, float] = {}
    gedeckt: dict[int, int] = {}
    bestes: dict[int, float] = {}
    vertreter: dict[int, Node] = {}
    for t, funde in pro_begriff.items():
        idf = math.log(gesamt / max((df or {}).get(t, len(funde)), 1)) + 1.0
        for n, w in funde:
            key = id(n)
            punkte[key] = punkte.get(key, 0.0) + w * idf
            gedeckt[key] = gedeckt.get(key, 0) + 1
            bestes[key] = max(bestes.get(key, 0.0), w)
            vertreter[key] = n

    kandidaten = []
    for key, n in vertreter.items():
        if bestes[key] < W_DESC * W_TEIL and gedeckt[key] < 2:
            continue  # nur ein Begriff, nur im Fließtext: Rauschen
        gueltig = n.gueltig(heute)
        if nur_gueltig and not gueltig:
            continue
        p = punkte[key] * (1.0 + gedeckt[key] / n_begriffe)
        p *= TYPE_MALUS.get(n.node_type, 1.0)
        kandidaten.append((n, gueltig, p))

    kandidaten.sort(key=lambda k: (not k[1], -k[2], not k[0].eigene,
                                   not k[0].timestamp, _umgekehrt(k[0].timestamp), k[0].slug))
    return [n for n, _, _ in kandidaten[:limit]]


def _umgekehrt(text: str) -> tuple:
    """Sortierschlüssel, der neuere (größere) Zeitstempel zuerst ordnet."""
    return tuple(-ord(c) for c in text)

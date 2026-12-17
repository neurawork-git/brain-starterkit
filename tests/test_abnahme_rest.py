"""Abnahme 2, A8: Gleichstand, Typvergleich, Datumsfelder."""
from __future__ import annotations

from brain_graph import BrainGraph

from conftest import schreibe_node

TAGS = "kaniferrol, rotation, ablauf, test"


def test_gleichstand_knoten_ohne_datum_gewinnt_nicht(tmp_path):
    w = tmp_path / "b"
    schreibe_node(w / "claims", "aaa-ohne-datum", tags=TAGS, datum="")
    schreibe_node(w / "claims", "zzz-mit-datum", tags=TAGS, datum="2026-03-03")
    treffer = [n.slug for n in BrainGraph(w).search("kaniferrol rotation")]
    assert treffer == ["zzz-mit-datum", "aaa-ohne-datum"]


def test_typ_vergleich_ohne_gross_klein(tmp_path):
    w = tmp_path / "b"
    schreibe_node(w / "claims", "n-gross", typ="Entity", tags=TAGS)
    schreibe_node(w / "claims", "n-klein", typ="entity", tags=TAGS)
    g = BrainGraph(w)
    assert {n.node_type for n in g.nodes()} == {"entity"}
    erg = g.search("kaniferrol rotation")
    assert len(erg) == 2


def test_check_decision_ohne_status_auch_grossgeschrieben(check, tmp_path):
    w = tmp_path / "b"
    schreibe_node(w / "decisions", "d1", typ="Decision", tags=TAGS, rumpf="[[d2]]\n")
    schreibe_node(w / "decisions", "d2", typ="decision", tags=TAGS, rumpf="[[d1]]\n")
    meldungen = " | ".join(check.pruefe(w))
    assert "d1.md: decision ohne 'status'" in meldungen.replace("decisions\\", "").replace("decisions/", "")


def test_falsches_datumsformat_ist_ein_ungueltiges_feld_und_check_meldet_es(check, tmp_path):
    w = tmp_path / "b"
    schreibe_node(w / "claims", "kaputt", tags=TAGS, extra="invalid_at: morgen\nvalid_from: 2026-1-5\n"
                  "review_after: 2026-01-01T10:00\n", rumpf="[[ok]]\n")
    schreibe_node(w / "claims", "ok", tags=TAGS, rumpf="[[kaputt]]\n")
    n = BrainGraph(w).get("kaputt")
    assert n.invalid_at == "" and n.valid_from == "" and n.review_after == ""
    assert n.ungueltige_felder == ["valid_from", "review_after", "invalid_at"]
    assert "kein Datum in valid_from, review_after, invalid_at" in n.line()
    meldungen = "\n".join(check.pruefe(w))
    for feld in ("invalid_at 'morgen'", "valid_from '2026-1-5'", "review_after '2026-01-01T10:00'"):
        assert feld in meldungen


def test_check_meldet_unlesbares_node_datum(check, tmp_path):
    w = tmp_path / "b"
    schreibe_node(w / "claims", "a", tags=TAGS, datum="gestern", rumpf="[[b]]\n")
    schreibe_node(w / "claims", "b", tags=TAGS, rumpf="[[a]]\n")
    assert any("date 'gestern' beginnt nicht mit einem Datum" in m for m in check.pruefe(w))

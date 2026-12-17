"""Ontologie: unbekannter `type` wird als Hinweis gemeldet; Doku und Beispiel-Vault decken alle Typen ab."""
from __future__ import annotations

import re

from conftest import REPO

SIEBEN = {"claim", "feedback", "reference", "entity", "project", "source", "decision"}


def test_typen_konstante_hat_die_sieben(check):
    assert set(check.TYPEN) == SIEBEN and len(check.TYPEN) == 7


def test_unbekannter_typ_ist_hinweis_kein_fehler(check, vault, capsys):
    (vault / "claims" / "eigener-typ.md").write_text(
        "---\nname: eigener-typ\ndescription: x\ntype: Vorfall\ntags: [t1, t2, t3, t4]\n"
        "date: 2026-01-01\n---\n[[postgres]]\n", encoding="utf-8")
    assert check.pruefe(vault) == []
    hinweise = check.typ_hinweise(vault)
    assert len(hinweise) == 1
    assert "eigener-typ.md" in hinweise[0] and "docs/ontologie.md" in hinweise[0]
    assert check.main([str(vault)]) == 0
    assert "Hinweis" in capsys.readouterr().out


def test_gross_klein_ist_egal(check, vault):
    (vault / "claims" / "gross.md").write_text(
        "---\nname: gross\ndescription: x\ntype: CLAIM\ntags: [t1, t2, t3, t4]\n"
        "date: 2026-01-01\n---\n[[postgres]]\n", encoding="utf-8")
    assert check.typ_hinweise(vault) == []


def test_beispiel_vault_hat_keine_typ_hinweise(check):
    assert check.typ_hinweise(REPO / "vault") == []


def test_jeder_typ_hat_beispiel_im_vault_und_steht_in_der_doku(check):
    doku = (REPO / "docs" / "ontologie.md").read_text(encoding="utf-8")
    vorhanden: dict[str, list] = {}
    for p in check.alle_dateien(REPO / "vault"):
        if not check._ist_node(REPO / "vault", p):
            continue
        felder, _ = check.lies(p)
        vorhanden.setdefault(str(check.feld(felder, "type")).lower(), []).append(p)
    for typ in check.TYPEN:
        assert vorhanden.get(typ), f"kein Beispiel für {typ} im vault/"
        assert f"`{typ}`" in doku, f"{typ} fehlt in docs/ontologie.md"
        assert any(p.stem in doku for p in vorhanden[typ]), f"{typ}: Beispiel nicht verlinkt"


def test_links_der_doku_zeigen_auf_vorhandene_dateien():
    doku_datei = REPO / "docs" / "ontologie.md"
    for ziel in re.findall(r"\]\((\.\./[^)#]+|[a-z0-9-]+\.md)\)", doku_datei.read_text(encoding="utf-8")):
        assert (doku_datei.parent / ziel).resolve().exists(), ziel

"""vault/check.py: Kopfformen, übersprungene Dateien, Waisen, Fälliges."""
from __future__ import annotations

from conftest import REPO, schreibe_node


def test_beispiel_vault_ist_sauber(check):
    assert check.pruefe(REPO / "vault") == []


def test_selftest_laeuft(check, capsys):
    check.selftest()
    assert "selftest ok" in capsys.readouterr().out


def test_natives_claude_code_format_wird_gelesen(check, tmp_path):
    (tmp_path / "a.md").write_text(
        "---\nname: a\ndescription: x\nmetadata:\n  node_type: memory\n  type: claim\n"
        "  timestamp: 2026-01-01\n  tags:\n    - eins\n    - zwei\n    - drei\n    - vier\n---\n[[b]]\n",
        encoding="utf-8")
    (tmp_path / "b.md").write_text(
        "---\nname: b\ndescription: y\nmetadata:\n  type: claim\n  timestamp: 2026-01-02\n"
        "  tags: [eins, zwei, drei, vier]\n---\n[[a]]\n", encoding="utf-8")
    assert check.pruefe(tmp_path) == []


def test_flaches_und_natives_format_verlangen_dasselbe(check, tmp_path):
    (tmp_path / "a.md").write_text(
        "---\nname: a\ndescription: x\nmetadata:\n  type: claim\n---\n[[a]]\n", encoding="utf-8")
    meldung = " | ".join(check.pruefe(tmp_path))
    assert "Feld 'tags' fehlt" in meldung
    assert "Feld 'date' fehlt" in meldung


def test_punktordner_und_unterstrichdateien_werden_uebersprungen(check, vault):
    (vault / ".daily").mkdir()
    (vault / ".daily" / "2026-01-01.md").write_text("# Log ohne Kopf\n[[gibt-es-nicht]]\n", encoding="utf-8")
    (vault / ".dream" / "2026-01-01").mkdir(parents=True)
    (vault / ".dream" / "2026-01-01" / "vorschlaege.md").write_text("ohne Kopf\n", encoding="utf-8")
    (vault / "decisions" / "_extra.md").write_text("ohne Kopf, mit [[tot]]\n", encoding="utf-8")
    assert check.pruefe(vault) == []


def test_indexverweis_zaehlt_nicht_als_anbindung(check, vault):
    schreibe_node(vault / "claims", "einsam", rumpf="Nur Text, keine Kante.\n")
    (vault / "MEMORY.md").write_text(
        (vault / "MEMORY.md").read_text(encoding="utf-8") + "\n- [[einsam]]\n", encoding="utf-8")
    assert any("einsam: Waise" in b for b in check.pruefe(vault))


def test_ausgehende_kante_genuegt(check, vault):
    schreibe_node(vault / "claims", "mit-kante", rumpf="Siehe [[postgres]].\n")
    assert check.pruefe(vault) == []


def test_links_in_code_sind_keine_kanten(check, vault):
    schreibe_node(vault / "claims", "nur-beispiel", rumpf="So schreibt man `[[irgendwas]]`.\n")
    befunde = check.pruefe(vault)
    assert any("nur-beispiel: Waise" in b for b in befunde)
    assert not any("irgendwas" in b for b in befunde)


def test_tagzahl_wird_geprueft(check, vault):
    schreibe_node(vault / "claims", "zu-wenig", tags="a, b, c")
    schreibe_node(vault / "claims", "zu-viel", tags="a, b, c, d, e, f, g, h, i")
    meldung = " | ".join(check.pruefe(vault))
    assert "zu-wenig.md: 3 Tags" in meldung
    assert "zu-viel.md: 9 Tags" in meldung


def test_decision_braucht_status(check, vault):
    schreibe_node(vault / "decisions", "ohne-status", typ="decision")
    assert any("decision ohne 'status'" in b for b in check.pruefe(vault))


def test_ungueltiges_datum_und_toter_nachfolger(check, vault):
    schreibe_node(vault / "claims", "alt", extra="sunset: 31.12.2026\nsuperseded_by: gibt-es-nicht\n")
    meldung = " | ".join(check.pruefe(vault))
    assert "sunset '31.12.2026' ist kein Datum" in meldung
    assert "superseded_by [[gibt-es-nicht]]" in meldung


def test_faellig_listet_die_vier_arten(check, vault):
    schreibe_node(vault / "claims", "pruefen", extra="review_after: 2026-05-01\n")
    schreibe_node(vault / "claims", "abgelaufen", extra="sunset: 2026-06-30\n")
    schreibe_node(vault / "claims", "abgeloest", extra="superseded_by: postgres\n")
    schreibe_node(vault / "claims", "spaeter", extra="valid_from: 2027-01-01\n")
    erg = check.faellig(vault, "2026-12-17")
    assert [z.split(" — ")[0] for z in erg["pruefen"]] == ["pruefen"]
    assert [z.split(" — ")[0] for z in erg["abgelaufen"]] == ["abgelaufen"]
    assert [z.split(" — ")[0] for z in erg["abgeloest"]] == ["abgeloest"]
    assert [z.split(" — ")[0] for z in erg["noch_nicht"]] == ["spaeter"]


def test_faellig_am_stichtag_zaehlt_und_davor_nicht(check, vault):
    schreibe_node(vault / "claims", "stichtag", extra="review_after: 2026-12-17\n")
    assert check.faellig(vault, "2026-12-16")["pruefen"] == []
    assert len(check.faellig(vault, "2026-12-17")["pruefen"]) == 1


def test_faellig_aufruf_und_exitcode(check, vault, capsys):
    assert check.main([str(vault), "--faellig", "--heute", "2026-01-01"]) == 0
    assert check.main([str(vault), "--faellig", "--heute", "2027-06-01"]) == 1
    assert "sicherung-ablageort-datenbank" in capsys.readouterr().out

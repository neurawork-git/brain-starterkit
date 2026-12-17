"""Maskierung im Erfassungspfad: Schlüsselmuster, Zuweisungen, Sperrliste."""
from __future__ import annotations

import json

import pytest

from conftest import PLUGIN, kontext_aus, lade_modul, starte_hook  # noqa: F401
from mask import GEHEIM, GESPERRT, lade_sperrliste, maskiere

# Die Fixtures werden zur Laufzeit zusammengesetzt, damit im Quelltext kein Muster steht,
# das scripts/scrub-check.sh (zu Recht) für einen echten Schlüssel hielte.
SK = "sk" + "-" + "A1b2C3d4E5f6G7h8I9j0K1l2"
SK_PROJ = "sk" + "-proj-" + "A1b2C3d4_E5f6G7h8-I9j0K1l2M3"
SK_ANT = "sk" + "-ant-api03-" + "Zz9Yy8Xx7Ww6Vv5Uu4Tt3Ss2Rr1"
GHP = "gh" + "p_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4"
GITHUB_PAT = "github" + "_pat_" + "11ABCDEFG0abcdefghijkl_mnopqrstuvwxyz0123"
AKIA = "AK" + "IA" + "ABCDEFGHIJKLMNOP"
SLACK = "xo" + "xb-" + "1234567890-abcdefghij"
BLOCK_ANFANG = "-----BEGIN " + "RSA PRIVATE KEY-----"
BLOCK_ENDE = "-----END " + "RSA PRIVATE KEY-----"


@pytest.mark.parametrize("geheimnis", [SK, SK_PROJ, SK_ANT, GHP, GITHUB_PAT, AKIA, SLACK])
def test_schluesselformen_werden_ersetzt(geheimnis):
    ergebnis = maskiere(f"Der Schlüssel {geheimnis} steht im Log.")
    assert geheimnis not in ergebnis
    assert GEHEIM in ergebnis
    assert ergebnis.startswith("Der Schlüssel ") and ergebnis.endswith(" steht im Log.")


def test_bearer_token():
    text = "curl -H 'Authorization: Bearer abcdef0123456789ABCDEF.-_~+/=' https://x.example"  # scrub-ok
    ergebnis = maskiere(text)
    assert "abcdef0123456789" not in ergebnis
    assert "Bearer " + GEHEIM in ergebnis
    assert "https://x.example" in ergebnis


def test_bearer_ohne_langen_wert_bleibt():
    assert maskiere("Bearer kurz") == "Bearer kurz"


def test_privater_schluesselblock_mehrzeilig():
    text = f"davor\n{BLOCK_ANFANG}\nMIIEvgIBADANBgkq\nzeile2\n{BLOCK_ENDE}\ndanach"
    ergebnis = maskiere(text)
    assert "MIIEvgIBADANBgkq" not in ergebnis
    assert ergebnis.startswith("davor\n") and ergebnis.endswith("\ndanach")


def test_abgeschnittener_schluesselblock_geht_bis_zum_ende():
    ergebnis = maskiere(f"davor\n{BLOCK_ANFANG}\nMIIEvgIBADANBgkq\nnoch mehr")
    assert "MIIEvgIBADANBgkq" not in ergebnis and "noch mehr" not in ergebnis
    assert ergebnis.startswith("davor")


@pytest.mark.parametrize("text, bleibt", [
    ("password=hunter2hunter2", "password="),  # scrub-ok
    ("PASSWORD: \"geheim-wert-123\"", "PASSWORD: \""),
    ("export API_TOKEN='abc123def456'", "API_TOKEN='"),  # scrub-ok
    ("db_passwort = meinPasswort99", "db_passwort = "),  # scrub-ok
    ('{"client_secret": "xyz98765wert"}', '"client_secret": "'),  # scrub-ok
    ("api-key: 0123456789abcdef", "api-key: "),  # scrub-ok
])
def test_zuweisungen(text, bleibt):
    ergebnis = maskiere(text)
    assert bleibt in ergebnis
    assert GEHEIM in ergebnis
    for wert in ("hunter2hunter2", "geheim-wert-123", "abc123def456", "meinPasswort99",
                 "xyz98765wert", "0123456789abcdef"):
        assert wert not in ergebnis


def test_kurze_werte_und_gewoehnliche_woerter_bleiben():
    text = "Das Token-Limit liegt bei 5, nicht höher. tokens: 5"
    assert maskiere(text) == text


def test_zugang_in_url():
    ergebnis = maskiere("postgres://admin:s3cretpw@db.example:5432/app")  # scrub-ok
    assert "s3cretpw" not in ergebnis and "admin:" not in ergebnis
    assert "db.example:5432/app" in ergebnis


def test_jwt():
    jwt = "ey" + "JhbGciOiJIUzI1NiJ9" + "." + "eyJzdWIiOiIxMjM0NTY3ODkwIn0" + "." + "abcdefghijklmnop12345"
    assert jwt not in maskiere(f"token im log: {jwt} ende")


def test_normaler_text_bleibt_unveraendert():
    text = "Wir haben beschlossen, den Umzug am Wochenende zu machen.\n\n- Punkt eins\n- Punkt zwei"
    assert maskiere(text) == text


def test_idempotent():
    text = f"password=hunter2hunter2 {SK} Bearer abcdef0123456789ABCDEF {BLOCK_ANFANG}\nx\n{BLOCK_ENDE}"  # scrub-ok
    einmal = maskiere(text, ["acme"])
    assert maskiere(einmal, ["acme"]) == einmal


def test_sperrliste_ersetzt_ohne_gross_klein(tmp_path):
    (tmp_path / ".scrub-terms").write_text(
        "# Kommentar\n\nMusterfirma GmbH\nmuster.example\r\nAcme\n", encoding="utf-8")
    begriffe = lade_sperrliste(tmp_path)
    assert begriffe == ["Musterfirma GmbH", "muster.example", "Acme"]
    ergebnis = maskiere("MUSTERFIRMA gmbh und musterXexample und ACME, acme.", begriffe)
    assert ergebnis == f"{GESPERRT} und musterXexample und {GESPERRT}, {GESPERRT}."


def test_sperrliste_laengerer_begriff_zuerst():
    ergebnis = maskiere("Acme Corp meldet sich", ["Acme", "Acme Corp"])
    assert ergebnis == f"{GESPERRT} meldet sich"


def test_fehlende_sperrliste_ist_keine_sperre(tmp_path):
    assert lade_sperrliste(tmp_path) == []
    assert lade_sperrliste(None) == []


def test_erfassung_schreibt_nur_geschwaerzten_auszug(tmp_path, monkeypatch, vault):
    """Ende zu Ende durch den Capture-Hook (PreCompact): Der Auszug im Zustandsordner ist schon sauber."""
    capture = lade_modul("capture_hook", PLUGIN / "hooks" / "capture.py")
    (vault / ".scrub-terms").write_text("Musterfirma\n", encoding="utf-8")
    transkript = tmp_path / "sitzung.jsonl"
    eintraege = [
        {"message": {"role": "user", "content": f"Nutze {SK} für Musterfirma"}},
        {"message": {"role": "assistant", "content": [{"type": "text", "text": "password=hunter2hunter2"}]}},  # scrub-ok
    ] + [{"message": {"role": "user", "content": f"weiter {i}"}} for i in range(4)]
    transkript.write_text("\n".join(json.dumps(e) for e in eintraege), encoding="utf-8")

    gestartet = []
    monkeypatch.setattr(capture, "starte_losgeloest", gestartet.append)
    monkeypatch.setenv("BRAIN_ROOT", str(vault))
    monkeypatch.setattr("sys.argv", ["capture.py", "compact"])
    import io, sys
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(
        json.dumps({"session_id": "s1", "transcript_path": str(transkript)}).encode())))
    capture.main()

    assert len(gestartet) == 1
    auszug = next((vault / ".state").glob("flush-compact-s1-*.md")).read_text(encoding="utf-8")
    assert SK not in auszug and "hunter2hunter2" not in auszug and "Musterfirma" not in auszug
    assert GEHEIM in auszug and GESPERRT in auszug


def test_flush_schreibt_nur_geschwaerzte_antwort(tmp_path, monkeypatch, vault):
    flush = lade_modul("flush_engine", PLUGIN / "engine" / "flush.py")
    auszug = tmp_path / "auszug.md"
    auszug.write_text("**User:** etwas", encoding="utf-8")
    monkeypatch.setenv("BRAIN_ROOT", str(vault))
    monkeypatch.setattr(flush, "frage_claude", lambda kontext, root: f"**Context:** Schlüssel {SK} benutzt")
    monkeypatch.setattr("sys.argv", ["flush.py", str(auszug), "s2"])
    flush.main()

    logs = list((vault / ".daily").glob("*.md"))
    assert len(logs) == 1
    inhalt = logs[0].read_text(encoding="utf-8")
    assert SK not in inhalt and GEHEIM in inhalt
    assert inhalt.startswith("# Daily Log: ")
    assert not auszug.exists()

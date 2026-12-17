"""Rückschritte der Maskierung (Schlussprüfung ee2945b gegen e5b45a4).

Eine Ausnahme für Eigenschaftsnamen darf nie am Namen allein hängen: der Wert muss erkennbar kein
Geheimnis sein. Die Beispielwerte stehen im Quelltext, deshalb tragen die Zeilen die Marke für das Gate."""
from __future__ import annotations

import pytest

from mask import GEHEIM, finde_zugaenge, maskiere

# (Zeile, Geheimnis): e5b45a4 schwärzte diese Zeilen, ee2945b ließ sie durch.
DURCHGERUTSCHT = [
    ("CACHE_PASSWORD=Sommer2026!", "Sommer2026!"),  # scrub-ok
    ("CACHE_PASSWORD=123456", "123456"),  # scrub-ok
    ("MAX_API_KEY=Xk9mPq2rTz7LwVb4Nc", "Xk9mPq2rTz7LwVb4Nc"),  # scrub-ok
    ("MAX_SECRET=hunter2hunter2", "hunter2hunter2"),  # scrub-ok
    ("MIN_PASSWORD: Kx9#mPq2", "Kx9#mPq2"),  # scrub-ok
    ("TOTAL_TOKEN=ghp_abcdefghijklmnopqrstuvwxyz0123456789", "ghp_abcdefghijklmnopqrstuvwxyz0123456789"),  # scrub-ok
    ("client_secret_id=Xk9mPq2rTz7LwVb4Nc", "Xk9mPq2rTz7LwVb4Nc"),  # scrub-ok
    ("client_secret_id=3f2a9c1e-77b4-4c0e-9d5a-1b2c3d4e5f60", "3f2a9c1e-77b4-4c0e-9d5a-1b2c3d4e5f60"),  # scrub-ok
    ("TOKEN_NAME=Xk9mPq2rTz7LwVb4Nc", "Xk9mPq2rTz7LwVb4Nc"),  # scrub-ok
    ("secretName: Sommer2026!", "Sommer2026!"),  # scrub-ok
    ("password_name = Tr0ub4dor&3", "Tr0ub4dor&3"),  # scrub-ok
    ("N_PASSWORD=Sommer2026!", "Sommer2026!"),  # scrub-ok
    ("secret_type: Sommer2026!", "Sommer2026!"),  # scrub-ok
    ("token_file=Sommer2026Lang", "Sommer2026Lang"),  # scrub-ok
    ("api_key_limit=Sommer2026!", "Sommer2026!"),  # scrub-ok
    ("token_url: https://nutzer:Sommer2026@example.org/x", "Sommer2026"),  # scrub-ok
    ("password_policy: Sommer2026!", "Sommer2026!"),  # scrub-ok
    ("cache_key: Xk9mPq2rTz7LwVb4Nc", "Xk9mPq2rTz7LwVb4Nc"),  # scrub-ok
    ("password=Summer[2026]", "Summer[2026]"),  # scrub-ok
    ("Authorization: Bearer AbCdEfGhIjKlMnOpQrStUv", "AbCdEfGhIjKlMnOpQrStUv"),  # scrub-ok
    ("Das Passwort ist QWERTZUIOP", "QWERTZUIOP"),  # scrub-ok
]


@pytest.mark.parametrize("zeile,geheimnis", DURCHGERUTSCHT)
def test_eigenschaftsname_allein_entschuldigt_keinen_wert(zeile, geheimnis):
    ergebnis = maskiere(zeile)
    assert geheimnis not in ergebnis and GEHEIM in ergebnis, ergebnis
    assert finde_zugaenge(zeile), "das Gate meldet die Zeile nicht"


# Werte, die erkennbar kein Geheimnis sind, bleiben auch bei Eigenschaftsnamen unverändert.
BLEIBT = [
    "max_tokens=4096",
    "cache_ttl=300",
    "token_count: 12",
    "TOKEN_TIMEOUT=30s",
    "token_expires: 2026-12-31",
    "token_url: https://example.org/oauth/token",
    "password_file=/etc/app/pw.txt",
    "token_file: secrets.txt",
    "token_type: bearer",
    "cache_key: build-linux-x64",
    "secret_name: my-secret-store",
    "api_key = os.environ[\"OPENAI_API_KEY\"]",  # scrub-ok
    "api_key=config[\"key\"]",  # scrub-ok
]


@pytest.mark.parametrize("zeile", BLEIBT)
def test_harmlose_werte_bei_eigenschaftsnamen_bleiben(zeile):
    assert maskiere(zeile) == zeile, maskiere(zeile)
    assert finde_zugaenge(zeile) == []


# Item 2: Sätze über Login, PIN und Passphrase bleiben, ein Wert in Geheimnisform fällt.
SAETZE = [
    "Der Login mit Google / Microsoft klappt",
    "Der Login mit Google / Office365 klappt",
    "Der Login mit Google / Office365 klappt nicht",
    "Die PIN ist 4831 Stellen lang",
    "Die PIN: 1234 am Gerät wird abgefragt",
    "die PIN-Eingabe am Gerät",
    "Eine Passphrase: sollte lang sein",
    "Passphrase: ist wichtig",
]


@pytest.mark.parametrize("satz", SAETZE)
def test_saetze_ueber_login_pin_und_passphrase_bleiben(satz):
    assert maskiere(satz) == satz, maskiere(satz)
    assert finde_zugaenge(satz) == []


WERTE = [
    ("Login mit max / Hunter2Hunter2", "Hunter2Hunter2"),  # scrub-ok
    ("Login mit max / Hunter2Hunter2.", "Hunter2Hunter2"),  # scrub-ok
    ("Die PIN ist 4831.", "4831"),  # scrub-ok
    ("PIN: 482913", "482913"),  # scrub-ok
    ("Passphrase: korrekt pferd batterie klammer", "batterie klammer"),  # scrub-ok
]


@pytest.mark.parametrize("text,geheimnis", WERTE)
def test_wert_in_geheimnisform_wird_weiter_geschwaerzt(text, geheimnis):
    ergebnis = maskiere(text)
    assert geheimnis not in ergebnis and GEHEIM in ergebnis, ergebnis
    assert finde_zugaenge(text)

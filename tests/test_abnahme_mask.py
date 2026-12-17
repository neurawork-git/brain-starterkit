"""Abnahme 2, A5 und A2: Maskierung deckt mehr Formen ab, ohne Prosa zu schwärzen.

Die Beispielwerte stehen im Quelltext, deshalb tragen die Zeilen die Marke für das Gate."""
from __future__ import annotations

import pytest

from mask import GEHEIM, finde_begriffe, finde_zugaenge, maskiere

AWS = "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY"  # scrub-ok

FAELLE = [
    ("Der AWS Secret Access Key lautet " + AWS + " und gilt für die Produktion.", AWS),  # scrub-ok
    ("Das AWS-Secret ist " + AWS, AWS),  # scrub-ok
    ("password:\n  Sommer2026Lang\nweiter", "Sommer2026Lang"),  # scrub-ok
    ("db_secret: |\n    hunter2hunter2\nnaechste: zeile", "hunter2hunter2"),  # scrub-ok
    ("Das Passwort für den Server ist Kx9#mPq2 und wird nie geteilt.", "Kx9#mPq2"),  # scrub-ok
    ("Das Kennwort der Datenbank lautet Sommer2026!", "Sommer2026!"),  # scrub-ok
    ("sshpass -p 'Sommer2026!' ssh admin@host.example", "Sommer2026!"),  # scrub-ok
    ("sshpass -p Sommer2026! ssh admin@host.example", "Sommer2026!"),  # scrub-ok
    ("sshpass -pSommer2026! scp a b", "Sommer2026!"),  # scrub-ok
    ("Der Schlüssel ist 9f86d081884c7d659a2feaa0c55ad015", "9f86d081884c7d659a2feaa0c55ad015"),  # scrub-ok
    ("Encryption key (hex) 9f86d081884c7d659a2feaa0c55ad015 für AES", "9f86d081884c7d659a2f"),  # scrub-ok
    ("Server=db;Password=Sommer 2026 lang;User=app", "Sommer 2026 lang"),  # scrub-ok
    ("Server=db;Password=Sommer 2026 lang", "Sommer"),  # scrub-ok
    ("DB_PASS=hunter2hunter2", "hunter2hunter2"),  # scrub-ok
    ("PASSWORD=hunter2hunter2", "hunter2hunter2"),  # scrub-ok
    ("API_KEY=abcdef123456", "abcdef123456"),  # scrub-ok
    ("ClientSecret=abcdef123456", "abcdef123456"),  # scrub-ok
    ("AWS_SECRET_ACCESS_KEY=" + AWS, AWS),  # scrub-ok
    ("PGPASSWORD=hunter2hunter2 psql", "hunter2hunter2"),  # scrub-ok
    ("Authorization: BEARER " + "A1b2C3d4E5f6G7h8I9j0K1l2", "A1b2C3d4E5f6G7h8I9j0K1l2"),  # scrub-ok
]


@pytest.mark.parametrize("text,geheimnis", FAELLE)
def test_form_wird_geschwaerzt_und_vom_gate_gefunden(text, geheimnis):
    ergebnis = maskiere(text)
    assert geheimnis not in ergebnis, ergebnis
    assert GEHEIM in ergebnis
    assert maskiere(ergebnis) == ergebnis  # idempotent
    assert finde_zugaenge(text), "das Gate muss denselben Fund melden"


def test_mehrzeiliger_wert_nennt_die_zeile_des_namens():
    text = "ein\nzwei\npassword:\n  Sommer2026Lang\nvier\n"  # scrub-ok
    assert finde_zugaenge(text) == [3]


def test_gate_zeilen_bei_mehreren_funden():
    text = "ok\nPGPASSWORD=hunter2hunter2\nnoch ok\nAuthorization: Bearer A1b2C3d4E5f6G7h8I9j0K1l2\n"  # scrub-ok
    assert finde_zugaenge(text) == [2, 4]


def test_yaml_unterschluessel_sind_kein_wert():
    text = "credentials:\n  username: admin\n  host: db\n"
    assert maskiere(text) == text


GEWOEHNLICH = [
    "Das Passwort ist zu kurz und muss geändert werden.",
    "Bitte ändere dein Passwort, bevor der Zugang abläuft.",
    "Der Schlüssel zum Erfolg ist eine saubere Übergabe zwischen den Teams.",
    "Das Token-Limit des Modells ist ein Thema für die nächste Sitzung.",
    "Wir rotieren den Schlüssel vierteljährlich und dokumentieren es im Betriebshandbuch.",
    "Ein Token ist die kleinste Einheit, die ein Sprachmodell verarbeitet.",
    "Das Passwort für den Server liegt im Passwortmanager, nicht im Repo.",
    "Der Schlüssel ist verloren gegangen, wir brauchen einen neuen Zugang.",
    "Das Kennwort war falsch, deshalb scheiterte die Anmeldung.",
    "Die Regel lautet: keine Passwörter in Tickets, auch nicht verschlüsselt.",
    "Der Token ist abgelaufen und muss erneuert werden.",
    "Passwort und Benutzername stehen im Tresor, nicht im Ticket.",
    "Der API-Schlüssel steht in der Konfiguration, der Wert wird dort gepflegt.",
]


@pytest.mark.parametrize("satz", GEWOEHNLICH)
def test_gewoehnliche_saetze_bleiben_unveraendert(satz):
    assert maskiere(satz) == satz
    assert finde_zugaenge(satz) == []


def test_begriffe_mit_zeilennummern_und_gleicher_wortlogik():
    text = "eins\nvon Acme\nCorp kam\nund ito sagt\nMonitor\n"
    treffer = finde_begriffe(text, ["acme corp", "ito"])
    assert (1, 2) in treffer and (2, 4) in treffer
    assert all(nr != 2 or z == 4 for nr, z in treffer)  # "Monitor" trifft "ito" nicht


QUELLTEXT = [
    "token = lies_token(root)",
    "token=self.token",
    "password=password",
    "tokenize='unicode61 remove_diacritics 2'",
    'print(f"Token: {lege_an}")',
    "secret = os.environ.get(name)",
    "token=<dein-token>",
    "api_key=${API_KEY}",
]


@pytest.mark.parametrize("zeile", QUELLTEXT)
def test_quelltext_statt_wert_wird_nicht_geschwaerzt(zeile):
    assert maskiere(zeile) == zeile and finde_zugaenge(zeile) == []


@pytest.mark.parametrize("zeile", ["token=abc123def456", "TOKEN=" + "x9" * 8, "secret = 'hunter2hunter2'",  # scrub-ok
                                   "password=geheim.12345"])  # scrub-ok
def test_aehnlich_aussehende_echte_werte_bleiben_geschwaerzt(zeile):
    assert GEHEIM in maskiere(zeile)


# --- Abnahme 3: gewöhnlicher Code und gewöhnliche Sätze bleiben, gängige Passwortformen fallen ----------

CODE_BLEIBT = [
    "max_tokens=4096",
    "num_tokens: 1500",
    "tokens_used=12345",
    "TOKEN_LIMIT=200000",
    "token_type: bearer",
    "cache_key: build-linux-x64",
    "credentials: include",
    "secretName: tls-cert-prod",
    "secret_name: my-secret-store",
    "passwordless: enabled",
    "password_policy: strict",
    "password_file=/etc/app/pw.txt",
    "token_url: https://example.org/oauth/token",
    'api_key = os.environ["OPENAI_API_KEY"]',
    'api_key=config["key"]',
]


@pytest.mark.parametrize("zeile", CODE_BLEIBT)
def test_gewoehnliche_code_und_konfigzeilen_bleiben_unveraendert(zeile):
    assert maskiere(zeile) == zeile, maskiere(zeile)
    assert finde_zugaenge(zeile) == []


SAETZE_BLEIBEN = [
    "Bearer Kommunikationsfehler wurden behoben",
    "Basic Authentication ist abgeschaltet",
    "Das Passwort war IT-seitig zurückgesetzt worden",
    "Das Passwort ist 14-stellig und läuft nach 90 Tagen ab.",
]


@pytest.mark.parametrize("satz", SAETZE_BLEIBEN)
def test_weitere_gewoehnliche_saetze_bleiben_unveraendert(satz):
    assert maskiere(satz) == satz, maskiere(satz)
    assert finde_zugaenge(satz) == []


PASSWORTFORMEN = [
    ("Zugang: Nutzer max, Pw: Tr0ub4dor&3", "Tr0ub4dor&3"),  # scrub-ok
    ('Mein Passwort lautet "blaues pferd tanzt"', "blaues pferd tanzt"),  # scrub-ok
    ("pw=Sommer2026!", "Sommer2026!"),  # scrub-ok
    ("Login mit max / Hunter2Hunter2", "Hunter2Hunter2"),  # scrub-ok
    ("Passphrase: korrekt pferd batterie klammer", "batterie klammer"),  # scrub-ok
    ("Die PIN ist 4831", "4831"),  # scrub-ok
]


@pytest.mark.parametrize("text,geheimnis", PASSWORTFORMEN)
def test_weitere_passwortformen_werden_geschwaerzt_und_gemeldet(text, geheimnis):
    ergebnis = maskiere(text)
    assert geheimnis not in ergebnis and GEHEIM in ergebnis, ergebnis
    assert maskiere(ergebnis) == ergebnis
    assert finde_zugaenge(text)

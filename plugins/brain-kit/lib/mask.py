"""Zugangsdaten schwärzen, bevor Text ins Tageslog oder an ein Modell geht.

Zwei Schichten:

1. Schlüsselmuster. Gängige Formen von API-Schlüsseln, Tokens und privaten
   Schlüsselblöcken, dazu Zuweisungen wie `password=...` und `token: ...`.
2. Sperrliste. `$BRAIN_ROOT/.scrub-terms`, eine Zeile je Begriff (`#` kommentiert),
   wird ohne Beachtung der Groß-/Kleinschreibung zu `[gesperrt]`.

Das ist ein Netz mit Maschen, kein Beweis: Ein Geheimnis in unüblicher Form rutscht
durch. Deshalb steht die Regel im Compile-Prompt dazu, und deshalb gehört das
Tageslog nicht in ein Repo (siehe `vault/.gitignore`).

Nur Standardbibliothek. `maskiere` ist idempotent: ein zweiter Durchlauf ändert nichts.
"""
from __future__ import annotations

import re
from pathlib import Path

GEHEIM = "[geheim]"
GESPERRT = "[gesperrt]"

_SCHLUESSELBLOCK = re.compile(
    r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY(?: BLOCK)?-----"
    r"[\s\S]*?"
    # Ein abgeschnittener Block (Transkript-Ende) hat kein END: dann bis zum Textende.
    r"(?:-----END [A-Z0-9 ]*PRIVATE KEY(?: BLOCK)?-----|\Z)"
)

# (Muster, Ersatz). Reihenfolge ist egal, weil sich die Treffer nicht überlappen.
_TOKENFORMEN = [
    # Anbieter-Schlüssel mit festem Präfix (sk-..., sk-ant-..., sk-proj-..., sk_live_...)
    (re.compile(r"\bsk-[A-Za-z0-9][A-Za-z0-9_\-]{15,}"), GEHEIM),
    (re.compile(r"\b[sr]k_(?:live|test)_[A-Za-z0-9]{10,}"), GEHEIM),
    # GitHub: klassische und feingranulare Tokens; GitLab, npm, Hugging Face
    (re.compile(r"\bgh[pousr]_[A-Za-z0-9]{16,}"), GEHEIM),
    (re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}"), GEHEIM),
    (re.compile(r"\bglpat-[A-Za-z0-9_\-]{16,}"), GEHEIM),
    (re.compile(r"\bnpm_[A-Za-z0-9]{30,}"), GEHEIM),
    (re.compile(r"\bhf_[A-Za-z0-9]{30,}"), GEHEIM),
    # AWS-Zugangskennung
    (re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b"), GEHEIM),
    # Slack (Token, App-Token, Webhook), Google (API-Key, OAuth-Token, Client-Secret)
    (re.compile(r"\bxox[abprs]-[A-Za-z0-9\-]{10,}"), GEHEIM),
    (re.compile(r"\bxapp-[A-Za-z0-9\-]{10,}"), GEHEIM),
    (re.compile(r"hooks\.slack\.com/services/[A-Za-z0-9/_\-]{10,}"), GEHEIM),
    (re.compile(r"\bAIza[0-9A-Za-z_\-]{30,}"), GEHEIM),
    (re.compile(r"\bya29\.[0-9A-Za-z_\-]{20,}"), GEHEIM),
    (re.compile(r"\bGOCSPX-[0-9A-Za-z_\-]{16,}"), GEHEIM),
    # Entra-Client-Secret: drei Zeichen, "8Q~", der Rest  # scrub-ok
    (re.compile(r"\b[A-Za-z0-9_.\-]{3}8Q~[A-Za-z0-9_.~\-]{20,}"), GEHEIM),
    # JWT: drei base64url-Teile, der erste beginnt mit {"
    (re.compile(r"\beyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}"), GEHEIM),
    # Bearer/Basic-Token im Header oder in Prosa
    (re.compile(r"\b(?P<name>Bearer)[ \t]+(?P<wert>[A-Za-z0-9._~+/=\-]{16,})", re.I), lambda m: _kopfwert(m, r"\d|[._~+/=\-]")),
    (re.compile(r"\b(?P<name>Basic)[ \t]+(?P<wert>[A-Za-z0-9+/]{12,}={0,2})", re.I), lambda m: _kopfwert(m, r"\d|[+/=]")),
    # Azure: Verbindungszeichenfolge und SAS-URL
    (re.compile(r"\b(AccountKey|SharedAccessKey|SharedAccessSignature|sig)=[A-Za-z0-9+/%=_\-]{10,}",
                re.I), r"\1=" + GEHEIM),
    # Zugang in URL: schema://[nutzer][:passwort]@host. Der Nutzer darf fehlen  # scrub-ok
    # (redis://:geheim@host), das Passwort darf / und @ enthalten: bis zum letzten @.  # scrub-ok
    (re.compile(r"(?<=://)[^\s/:@]*(?::[^\s]*)?@(?=[^\s/@]+)"), GEHEIM + "@"),
    # CLI-Formen: --password x, mysql -pGEHEIM, az login ... -p x, curl -u nutzer:pw  # scrub-ok
    (re.compile(r"(--(?:password|passwd|pass|client-secret))(?:=|[ \t]+)(?!\[geheim\])[^\s\"'`]{3,}",
                re.I), r"\1 " + GEHEIM),
    (re.compile(r"(\bmysql(?:dump|admin)?\b[^\n]*?[ \t]-p)(?!\[geheim\])[^\s\"'`]{3,}"), r"\1" + GEHEIM),
    (re.compile(r"(\baz[ \t]+login\b[^\n]*?[ \t]-p[ \t]+)(?!\[geheim\])[^\s\"'`]{3,}"), r"\1" + GEHEIM),
    (re.compile(r"(\bsshpass\b[^\n]*?[ \t]-p[ \t]*)(?![\"']?\[geheim\])(?:'[^'\n]{2,}'|\"[^\"\n]{2,}\"|[^\s\"'`]{3,})"),
     r"\1" + GEHEIM),
    (re.compile(r"(\bcurl\b[^\n]*?[ \t](?:-u|--user)[ \t]+[^\s:]+:)(?!\[geheim\])[^\s\"'`]{3,}"),
     r"\1" + GEHEIM),
]

# Zuweisung: Name enthält ein Schlüsselwort, danach `=` oder `:`, danach der Wert.
# Starke Wörter dürfen irgendwo im Namen stehen, schwache (pass, key, auth) nur als letztes
# Segment (DB_PASS, STRIPE_KEY, SMTP_AUTH), damit `bypass` und `monkey` ruhig bleiben.
_STARK = (
    r"password|passwort|passwd|passphrase|kennwort|pwd|secret|token(?!iz)|api[_\-]?key|apikey|"
    r"access[_\-]?key|private[_\-]?key|client[_\-]?secret|credential"
)
_SCHWACH = r"pass|key|auth|pw"
_NAME = (rf"(?:[A-Za-z0-9_.\-]*(?:{_STARK})[A-Za-z0-9_.\-]*)"
         rf"|(?:(?<![A-Za-z0-9])(?:[A-Za-z0-9]+[_.\-])*(?:{_SCHWACH}))")
_ZUWEISUNG = re.compile(
    rf"(?P<name>{_NAME})"
    r"(?P<sep>[\"']?[ \t]*[:=][ \t]*)"
    # Wert in Anführungszeichen darf Leerzeichen enthalten. Unquotiert endet er an Leerraum,
    # außer er steht in einer Zeichenfolge mit `;` als Trenner (`Password=Sommer 2026 lang;User=x`):  # scrub-ok
    # dann reicht er bis zum Trennzeichen.
    r"(?:(?P<q>[\"'])(?P<qwert>[^\"'\n]{3,}?)(?P=q)"
    r"|(?!\[(?:geheim|gesperrt)\])(?P<wert>[^\s\"'`;]{3,}(?:[ \t]+[^\s\"'`;=&|<>]{1,40}){1,4}(?=;)|[^\s\"'`]{3,}))",
    re.I,
)
# YAML: Name und Doppelpunkt am Zeilenende, der Wert allein in der Folgezeile (auch nach `|`/`>`).
_FOLGEZEILE = re.compile(
    rf"(?P<kopf>(?P<name>{_NAME})[\"']?[ \t]*:[ \t]*(?:[|>][+\-]?\d?[ \t]*)?\r?\n[ \t]+)"
    r"(?P<q>[\"']?)(?P<wert>[^\s\"'`#\-\[{][^\s\"'`]{2,})(?P=q)(?<!:)(?=[ \t]*(?:\r?\n|\Z))",
    re.I,
)
_KEIN_GEHEIMNIS = frozenset({"true", "false", "null", "none", "yes", "no", "ja", "nein", "on", "off"})

# Prosa: "Das Passwort ist Sommer2026!", "Das Passwort für den Server ist Kx9#mPq2", "Kennwort  # scrub-ok
# lautet: xyz". Gewöhnliche Sätze ("Das Passwort ist zu kurz") bleiben: der Wert muss nach
# Zugang aussehen (Ziffer, Sonderzeichen, Binnen-Großbuchstabe) oder in Anführungszeichen stehen.
_PROSA = re.compile(
    r"\b(?P<name>passwort|kennwort|password|passwd)(?:[ \t]+[^\W\d_]+){0,5}?"
    r"(?P<sep>[ \t]+(?:ist|lautet|lautete|is|war|was)[ \t]*:?[ \t]*)"
    r"(?:(?P<q>[\"'])(?P<qwert>[^\"'\n]{3,}?)(?P=q)|(?P<wert>[^\s\"'`]{3,}))",
    re.I,
)
# Schlüssel in Prosa ("Der AWS Secret Access Key lautet wJalr...", "the token is ghx..."): nur
# ein langer Wert aus Buchstaben und Ziffern gilt als Schlüssel, ein Wort wie "wichtig" nicht.
_PROSA_SCHLUESSEL = re.compile(
    r"\b(?P<name>secret|token|key|schl(?:ü|ue)ssel|geheimnis)(?:[ \t]+[^\W\d_]+){0,3}?"
    r"(?P<sep>[ \t]+(?:ist|lautet|lautete|is|war|was)[ \t]*:?[ \t]*|[ \t]*[:=][ \t]*)"
    r"(?P<q>[\"']?)(?P<wert>[A-Za-z0-9+/_=~.\-]{16,})(?P=q)",
    re.I,
)
# 32 bis 128 Hex-Zeichen unmittelbar nach einem Schlüsselwort: ein Hex-Schlüssel. Ein Git-Hash
# ohne Schlüsselwort davor bleibt stehen.
_HEXSCHLUESSEL = re.compile(
    r"(?P<kopf>\b(?:schl(?:ü|ue)ssel|key|secret|token|geheimnis|salt|seed)\b[^\n]{0,40}?(?<![0-9A-Za-z]))"
    r"(?P<wert>[0-9a-fA-F]{32,128})(?![0-9A-Za-z])",
    re.I,
)

# Lange Base64-Folge nach `=` oder `:` mit Groß-, Kleinbuchstaben und Ziffer: ein Schlüssel
# ohne Schlüsselwort davor. Reine Hex-Hashes (Git-Commit, Prüfsumme) haben keine Großbuchstaben.
_LANG = re.compile(r"(?P<sep>[:=][ \t]*[\"']?)(?P<wert>[A-Za-z0-9+/]{32,}={0,2})")

# Passphrase (der Rest der Zeile, mehrere Wörter), PIN (vier bis acht Ziffern) und "Login mit nutzer / passwort".
# Alle drei greifen nur, wenn ein Wert in Geheimnisform folgt: ein Satz über die Passphrase, die PIN oder den
# Login ("Der Login mit Google / Office365 klappt", "die PIN 4831 Stellen lang") bleibt unverändert.
_PASSPHRASE = re.compile(r"(?P<kopf>\bpass[ \-]?phrase\b[\"']?[ \t]*[:=][ \t]*)(?![ \t])(?!\[geheim)(?P<wert>[^\n]{4,})", re.I)
_PIN = re.compile(r"(?P<kopf>\bpin\b[ \t]*(?:ist|lautet|is|war|[:=])[ \t]*)(?P<wert>\d{4,8})(?=[ \t]*(?:[.,;:!?)\"'\u2019]|\r?$))",
                  re.I | re.M)
_LOGIN_SLASH = re.compile(
    r"(?P<kopf>\b(?:login|anmeldung|anmelden|zugangsdaten|zugang)\b[^\n/]{0,40}?[ \t]/[ \t]*)"
    r"(?P<wert>[^\s\"'`/]{6,})(?=[ \t]*(?:[.,;:!?)\"'\u2019]|\r?$))", re.I | re.M)
# Erstes Wort einer Passphrase-Zeile, das einen Satz verrät und keine Passphrase beginnt.
_FUNKTIONSWORTE = frozenset({
    "ist", "sind", "war", "wird", "wurde", "hat", "kann", "soll", "sollte", "muss", "darf", "eine", "ein", "einer",
    "der", "die", "das", "den", "dem", "mindestens", "mit", "und", "oder", "bitte", "nie", "nicht", "kein", "keine",
    "wichtig", "lang", "kurz", "sicher", "is", "are", "should", "must", "can", "the", "a", "an", "with", "and", "or",
    "not", "please", "required", "optional", "at", "of", "for", "to", "wie", "wenn", "dass", "zu", "für", "im", "in"})


def _passphrase_wert(wert: str) -> bool:
    woerter = wert.split()
    if not woerter or woerter[0].strip("\"',.:;").lower() in _FUNKTIONSWORTE:
        return False
    return len(woerter) >= 3 or any(_sieht_nach_zugang_aus(w) for w in woerter)


def _nur_wert(m: re.Match[str]) -> str:
    wert = m.group("wert").rstrip(".,;:")
    if wert.startswith("[geheim"):
        return m.group(0)
    if m.re is _PASSPHRASE and not _passphrase_wert(wert):
        return m.group(0)
    if m.re is _LOGIN_SLASH and not (re.search(r"\d", wert) and re.search(r"[A-Za-z]", wert)):
        return m.group(0)
    return f"{m.group('kopf')}{GEHEIM}{m.group('wert')[len(wert):]}"


# Ein abgeschnittener Block: Base64-Zeilen vor einer END-Zeile, deren BEGIN fehlt.
_BLOCKENDE = re.compile(
    r"(?:^[A-Za-z0-9+/=]{40,}[ \t]*\r?\n)+-----END [A-Z0-9 ]*PRIVATE KEY(?: BLOCK)?-----", re.M)


# Platzhalter statt Wert: `password=...`, `token=<token>`, `key=${KEY}`, `secret={{ wert }}`.
_PLATZHALTER = re.compile(r"^(?:[.\-_*#?xX]+|<[^<>]*>|\$\{?[A-Za-z_][A-Za-z0-9_]*\}?|\{[^{}]*\}|\{\{.*\}\}|%[A-Za-z_]+%)$")
# Quelltext statt Wert: `token = lies_token(root)`, `token=self.token`, `token=token` (Parameter durchreichen).
_CODE = re.compile(r"^(?:[A-Za-z_][\w.]*\(|[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)+[,;)]*$)")
# Zugriff `os.environ["X"]`, `config["key"]`: der unquotierte Wert endet an der öffnenden Klammer, danach folgt
# ein Anführungszeichen. `abc[1]` oder `Pass[word` ist kein Zugriff.
_ZUGRIFF = re.compile(r"^[A-Za-z_][\w.]*\[$")
# Namen, die ein Schlüsselwort tragen, aber eine Eigenschaft BESCHREIBEN (max_tokens, token_type,
# secretName, cache_key). Der Name allein entschuldigt nichts: eine Ausnahme gilt nur, wenn das LETZTE
# Namenssegment eine Eigenschaft nennt UND der Wert zu dieser Eigenschaft passt (Zahl zu `limit`, Pfad
# zu `file`, Aufzählungswort zu `type`). `CACHE_PASSWORD=…`, `MAX_API_KEY=…`, `TOKEN_NAME=ghp_…` bleiben  # scrub-ok
# geschwärzt: dort endet der Name auf ein Geheimniswort oder der Wert passt nicht.
_ZAHLNAMEN = frozenset({"limit", "count", "used", "usage", "ttl", "expires", "expiry", "length", "size",
                        "budget", "lifetime", "timeout", "tokens"})
_ARTNAMEN = frozenset({"type", "kind", "mode", "provider", "algorithm", "alg", "header", "policy", "field",
                       "credentials", "credential", "auth"})
_URLNAMEN = frozenset({"url", "uri", "endpoint"})
_PFADNAMEN = frozenset({"file", "path", "dir", "mount"})
_REFNAMEN = frozenset({"name", "id", "ref"})
# Aufzählungswerte statt Geheimnis: `credentials: include`, `auth: basic`, `token_type: bearer`.
_AUFZAEHLUNG = frozenset({"include", "omit", "same-origin", "bearer", "basic", "enabled", "disabled", "required",
                          "optional", "strict", "auto", "default", "manual", "internal", "external", "oauth",
                          "oauth2", "jwt", "cookie", "header", "env", "file", "vault", "azure", "aws", "gcp",
                          "github", "google", "microsoft", "keycloak", "ldap", "saml", "oidc", "local",
                          "static", "dynamic", "kubernetes", "none", "true", "false"})
_ZAHL = re.compile(r"^[+\-]?\d+(?:[.,]\d+)?(?:ms|s|sec|m|min|h|d|k|kb|mb|gb)?$|"
                   r"^\d{4}-\d\d-\d\d(?:[T ][\d:.]+Z?)?$|^P(?:\d+[YMWD])+(?:T(?:\d+[HMS])+)?$", re.I)
_URL = re.compile(r"^(?:https?://[^\s@?#]+|/[\w./\-]*)$", re.I)  # scrub-ok
_PFAD = re.compile(r"^(?:[A-Za-z]:)?[~.]?[\w.\-]*[/\\][\w./\\\-]*$|^[\w\-]+\.[A-Za-z]{1,5}$")
_BEZEICHNER = re.compile(r"^[a-z]+\d{0,2}(?:-[a-z]+\d{0,2})+$")
_ALG = re.compile(r"^(?:hs|rs|es|ps)\d{3}$", re.I)


def _segmente(name: str) -> list[str]:
    return [x.lower() for x in re.split(r"[_.\-]+|(?<=[a-z])(?=[A-Z])", name) if x]


def _ist_eigenschaft(name: str, wert: str) -> bool:
    """True, wenn Name UND Wert zeigen, dass hier eine Eigenschaft steht und kein Zugang."""
    w = wert.rstrip(",;)")
    seg = _segmente(name)
    if not seg:
        return False
    if "passwordless" in seg or "passwortlos" in seg:
        return w.lower() in _AUFZAEHLUNG
    letzt = seg[-1]
    if letzt in _ZAHLNAMEN:
        return bool(_ZAHL.match(w))
    if letzt in _ARTNAMEN:
        return w.lower() in _AUFZAEHLUNG or bool(_ALG.match(w))
    if letzt in _URLNAMEN:
        return bool(_URL.match(w))
    if letzt in _PFADNAMEN:
        return bool(_PFAD.match(w))
    if letzt in _REFNAMEN or (letzt == "key" and seg[0] == "cache"):
        return bool(_BEZEICHNER.match(w))
    return False


def _kopfwert(m: re.Match[str], muster: str) -> str:
    """Bearer/Basic: nur ein Wert mit Ziffer oder Sonderzeichen ist ein Token; ein Wort wie
    "Kommunikationsfehler" ist Prosa."""
    wert = m.group("wert")
    if wert == GEHEIM or not (re.search(muster, wert) or re.search(r"[a-zäöüß][A-ZÄÖÜ]", wert)):
        return m.group(0)
    return f"{m.group('name')} {GEHEIM}"


_NAMENSWORT = frozenset({"password", "passwort", "passwd", "kennwort", "pwd", "secret", "token", "key", "pass",
                         "auth", "apikey", "credential", "credentials"})


def _zuweisung(m: re.Match[str]) -> str:
    wert = m.group("wert") or m.group("qwert")
    if _ist_eigenschaft(m.group("name"), wert):
        return m.group(0)
    if ("passphrase" in m.group("name").lower() and not m.group("q")
            and wert.lower().strip(",;)") in _FUNKTIONSWORTE):
        return m.group(0)
    if wert in (GEHEIM, GESPERRT) or wert.lower() in _KEIN_GEHEIMNIS or _PLATZHALTER.match(wert):
        return m.group(0)
    if not m.group("q") and (_CODE.match(wert) or wert.rstrip(",;)").lower() in _NAMENSWORT
                             or (_ZUGRIFF.match(wert) and m.string[m.end():m.end() + 1] in ("\"", "'"))):
        return m.group(0)
    # Ein nacktes `key`, `pass` oder `auth` ist im Code meist ein Parameter (`sort(key=len)`,
    # `key: wert` in einer Erklärung): nur ein Wert, der wie ein Schlüssel aussieht, zählt.
    if m.group("name").lower() in ("key", "pass", "auth", "pw") and not (
            len(wert) >= 8 and re.search(r"\d", wert) and re.search(r"[A-Za-z]", wert)):
        return m.group(0)
    q = m.group("q") or ""
    return f"{m.group('name')}{m.group('sep')}{q}{GEHEIM}{q}"


def _sieht_nach_zugang_aus(wert: str) -> bool:
    """Ziffer, Sonderzeichen oder ein Großbuchstabe nach dem ersten Zeichen: so sieht ein
    Passwort aus. Ein Wort wie "falsch" oder "Geheimnis" nicht."""
    kern = wert.rstrip(".,;:!?)")
    if re.match(r"\d{1,3}-[a-zäöüß]+$", kern):  # "14-stellig": ein Satzteil, kein Passwort
        return False
    return bool(re.search(r"\d", kern) or re.search(r"[^\w\-]|_", kern)
                or re.search(r"[a-zäöüß][A-ZÄÖÜ]", kern) or re.fullmatch(r"[A-ZÄÖÜ]{6,}", kern)
                or wert[len(kern):] == "!")


def _prosa(m: re.Match[str]) -> str:
    q = m.group("q") or ""
    gruppe = "qwert" if q else "wert"
    wert = m.group(gruppe)
    if wert in (GEHEIM, GESPERRT):
        return m.group(0)
    if not q and not _sieht_nach_zugang_aus(wert):
        return m.group(0)
    return f"{m.group(0)[:m.start(gruppe) - m.start(0) - len(q)]}{q}{GEHEIM}{q}"


def _prosa_schluessel(m: re.Match[str]) -> str:
    wert = m.group("wert").rstrip(".,;:")
    if wert in (GEHEIM, GESPERRT) or not (re.search(r"\d", wert) and re.search(r"[A-Za-z]", wert)):
        return m.group(0)
    q = m.group("q")
    return f"{m.group(0)[:m.start('wert') - m.start(0) - len(q)]}{q}{GEHEIM}{q}"


def _hex(m: re.Match[str]) -> str:
    return f"{m.group('kopf')}{GEHEIM}"


def _folgezeile(m: re.Match[str]) -> str:
    wert = m.group("wert")
    if wert in (GEHEIM, GESPERRT) or wert.lower() in _KEIN_GEHEIMNIS:
        return m.group(0)
    q = m.group("q")
    return f"{m.group('kopf')}{q}{GEHEIM}{q}"


def _lang(m: re.Match[str]) -> str:
    w = m.group("wert")
    if (re.search(r"[A-Z]", w) and re.search(r"[a-z]", w) and re.search(r"\d", w)
            and w.count("/") < 2):
        return f"{m.group('sep')}{GEHEIM}"
    return m.group(0)


def _lies_text(datei: Path) -> str:
    """Text einer Listendatei. UTF-16 (so schreibt Windows PowerShell 5.1 bei `>`) wird am
    BOM erkannt; sonst UTF-8, mit oder ohne BOM."""
    roh = datei.read_bytes()
    if roh.startswith((b"\xff\xfe", b"\xfe\xff")):
        return roh.decode("utf-16")
    return roh.decode("utf-8-sig", errors="replace")


def lade_sperrliste(wurzel: Path | str | None) -> list[str]:
    """Begriffe aus `<wurzel>/.scrub-terms`. Fehlt die Datei: leere Liste.

    Eine Datei, die sich nicht als Text lesen lässt (NUL-Zeichen, Ersatzzeichen), ist ein
    Fehler und kein Grund, ohne Sperrliste weiterzumachen: ValueError.
    """
    if not wurzel:
        return []
    datei = Path(wurzel) / ".scrub-terms"
    try:
        text = _lies_text(datei)
    except OSError:
        return []
    begriffe = []
    for zeile in text.splitlines():
        zeile = zeile.strip()
        if not zeile or zeile.startswith("#"):
            continue
        if "\x00" in zeile or "�" in zeile:
            raise ValueError(f"{datei.name} ist nicht als UTF-8 oder UTF-16 lesbar")
        begriffe.append(zeile)
    return begriffe


def begriff_muster(begriff: str) -> re.Pattern[str]:
    """Muster für einen gesperrten Begriff, ohne Beachtung der Groß-/Kleinschreibung.

    Leerzeichen, Bindestrich und Unterstrich im Begriff treffen jede Folge davon
    ("acme corp" findet "Acme  Corp", "Acme-Corp", "Acme\nCorp"). Kurze Begriffe (unter fünf
    Zeichen) gelten nur als ganzes Wort, sonst verrät "Mon[gesperrt]r" den Namen im Rest.
    Längere ersetzen auch mitten im Wort, damit Komposita ("Acme-Rechnung", "Acmerechnung")
    nicht durchrutschen.
    """
    teile = re.split(r"[\s\-_]+", begriff)
    muster = r"[\s\-_]+".join(re.escape(t) for t in teile if t)
    if len(begriff) < 5:
        muster = rf"(?<!\w){muster}(?!\w)"
    return re.compile(muster, re.I)


# Alle Regeln in der Reihenfolge, in der `maskiere` sie anwendet: (Muster, Ersatz). Der Ersatz
# ist eine Vorlage oder eine Funktion, die den Treffer (unverändert, wenn er harmlos ist)
# zurückgibt. Daraus leitet sich auch `finde_zugaenge` ab: das Gate `scripts/scrub-check.sh`
# fragt dieselben Regeln, es gibt keine zweite Musterliste, die auseinanderlaufen könnte.
_REGELN: list[tuple[re.Pattern[str], object]] = [
    (_SCHLUESSELBLOCK, "[geheim: Schlüsselblock]"),
    (_BLOCKENDE, "[geheim: Schlüsselblock]"),
    *_TOKENFORMEN,
    (_PROSA, _prosa),
    (_PROSA_SCHLUESSEL, _prosa_schluessel),
    (_PASSPHRASE, _nur_wert),
    (_PIN, _nur_wert),
    (_LOGIN_SLASH, _nur_wert),
    (_HEXSCHLUESSEL, _hex),
    (_FOLGEZEILE, _folgezeile),
    (_ZUWEISUNG, _zuweisung),
    (_LANG, _lang),
]


def maskiere(text: str, sperrliste: list[str] | None = None) -> str:
    """Text mit geschwärzten Zugangsdaten und gesperrten Begriffen."""
    for muster, ersatz in _REGELN:
        text = muster.sub(ersatz, text)
    # Längere Begriffe zuerst: "acme corp" vor "acme", sonst bliebe " corp" stehen.
    for begriff in sorted(set(sperrliste or []), key=len, reverse=True):
        text = begriff_muster(begriff).sub(GESPERRT, text)
    return text


def _zeile_von(text: str, offset: int) -> int:
    return text.count("\n", 0, offset) + 1


def finde_zugaenge(text: str) -> list[int]:
    """Zeilennummern (ab 1), in denen eine Regel von `maskiere` etwas schwärzen würde.

    Gefunden wird auf dem Originaltext, nicht Regel für Regel auf dem Ergebnis der vorigen:
    Eine Zeile zählt, sobald irgendeine Regel dort etwas ändern würde. Ein mehrzeiliger
    Treffer (Schlüsselblock, YAML-Wert in der Folgezeile) zählt mit der Zeile, in der er beginnt.
    """
    zeilen: set[int] = set()
    for muster, ersatz in _REGELN:
        for m in muster.finditer(text):
            neu = ersatz(m) if callable(ersatz) else m.expand(ersatz)
            if neu != m.group(0):
                zeilen.add(_zeile_von(text, m.start()))
    return sorted(zeilen)


def finde_begriffe(text: str, sperrliste: list[str]) -> list[tuple[int, int]]:
    """(Nummer des Begriffs ab 1, Zeilennummer) für jeden Treffer der Sperrliste. Gleiche
    Wortlogik wie `maskiere`: Leerzeichen, Bindestrich und Unterstrich sind austauschbar,
    kurze Begriffe gelten nur als ganzes Wort."""
    treffer: set[tuple[int, int]] = set()
    for nr, begriff in enumerate(sperrliste, 1):
        for m in begriff_muster(begriff).finditer(text):
            treffer.add((nr, _zeile_von(text, m.start())))
    return sorted(treffer)

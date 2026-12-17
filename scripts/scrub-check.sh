#!/usr/bin/env bash
# Gate vor jedem Push in ein öffentliches Repo: nichts Internes im Baum.
#
#   scripts/scrub-check.sh kundenname anderer-kunde ...   # Begriffe als Argumente
#   scripts/scrub-check.sh                                # Begriffe aus .scrub-terms
#   scripts/scrub-check.sh -f /pfad/zur/liste.txt         # Begriffe aus einer anderen Datei
#   scripts/scrub-check.sh --historie                     # zusätzlich die Historie (git log -p --all)
#
# Ohne Argumente und ohne -f gilt die erste vorhandene Liste: `.scrub-terms` im Repo, sonst
# `$BRAIN_ROOT/.scrub-terms` (dieselbe Liste, die Erfassung und /promote benutzen).
#
# Die Begriffe stehen bewusst NICHT in diesem Skript: eine gepflegte Kundenliste im
# öffentlichen Repo wäre genau das Leck, das dieses Gate verhindern soll. .scrub-terms
# ist gitignored — eine Zeile je Begriff, # als Kommentar.
#
# Begriffe sind Namen, keine Muster: Sie werden wörtlich gesucht, ohne Beachtung der
# Groß-/Kleinschreibung. Ein Punkt in "acme.example" ist ein Punkt, kein Joker, und ein
# Sonderzeichen bricht nichts. Gesucht wird in `scripts/scrub_zugang.py` (ein Durchlauf statt
# eines grep je Datei und Begriff; das war unter Windows minutenlang). Die Zugangsmuster
# kommen aus `plugins/brain-kit/lib/mask.py`, derselben Quelle wie die Maskierung.
#
# Geprüft werden alle Dateien, die git kennt oder die ein `git add` aufnehmen würde
# (neu und nicht ignoriert) — nicht nur die bereits eingecheckten —, vom Repo-Wurzelordner
# aus, egal wo das Skript gestartet wird. Geprüft werden Inhalt UND Dateiname. Dateien mit
# Nicht-ASCII-Namen zählen mit; UTF-16-Dateien werden als Text gelesen; andere Binärdateien
# werden nicht durchsucht, aber am Ende gezählt. Die Ausgabe nennt nur Datei und
# Zeilennummer, nie den gefundenen Text: sie landet oft in einem Chat. Eine Zeile mit der
# Marke `scrub-ok` gilt bei den Zugangsmustern als bekanntes Beispiel (Testdaten, Quelltext
# der Muster selbst); Begriffe der Sperrliste überspringt die Marke nie.
#
# Mit --historie werden zusätzlich alle Commits aller Zweige durchsucht (Begriffe und
# Zugangsmuster): Ein Begriff, der einmal im Verlauf stand, ist veröffentlicht, auch wenn der
# Baum heute sauber ist. Die Ausgabe nennt nur Commit-Kürzel.
#
# Exit 0 = sauber, 1 = Treffer, 2 = Aufruffehler (keine Begriffe, kein Python, kein Repo).
set -u

# Zugangsdaten: keine eigene Musterliste. Die Regeln stehen EINMAL in
# plugins/brain-kit/lib/mask.py (dieselben, mit denen das Erfassen schwärzt); scripts/scrub_zugang.py
# fragt sie ab. Das Gate und die Maskierung können so nicht auseinanderlaufen, und die Prüfung
# gilt ohne Beachtung der Groß-/Kleinschreibung (PASSWORD=, ClientSecret=, Bearer, ...).
skript_ordner="$(cd "$(dirname "$0")" && pwd)"
zugang_py="$skript_ordner/scrub_zugang.py"
python_bin=""
for kandidat in python python3 py; do
  if command -v "$kandidat" >/dev/null 2>&1 \
     && "$kandidat" -c "import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)" >/dev/null 2>&1; then
    python_bin="$kandidat"
    break
  fi
done
[ -f "$zugang_py" ] || { echo "scrub_zugang.py fehlt neben dem Skript: Zugangsmuster nicht prüfbar." >&2; exit 2; }
[ -n "$python_bin" ] || { echo "Kein Python 3.9+ gefunden: Zugangsmuster nicht prüfbar." >&2; exit 2; }

begriffe=()
liste=""
historie=0

# Argumente vor dem Wechsel in den Repo-Ordner auflösen: ein relativer -f-Pfad gilt für den
# Ort, an dem der Aufruf geschah.
while [ "${1:-}" = "-f" ] || [ "${1:-}" = "--historie" ]; do
  if [ "$1" = "--historie" ]; then
    historie=1
    shift
    continue
  fi
  liste="${2:-}"
  [ -n "$liste" ] && [ -f "$liste" ] || { echo "Begriffsdatei fehlt: ${2:-<kein Pfad>}" >&2; exit 2; }
  liste="$(cd "$(dirname "$liste")" && pwd)/$(basename "$liste")"
  shift 2
done

wurzel=$(git rev-parse --show-toplevel 2>/dev/null) || { echo "Kein git-Repository." >&2; exit 2; }
cd "$wurzel" || exit 2

# Hat die Datei NUL-Bytes (UTF-16 oder binär)?
hat_nul() { [ "$(tr -d '\000' < "$1" | wc -c)" -ne "$(wc -c < "$1")" ]; }
# UTF-16 erkennt man am BOM.
ist_utf16() { case "$(head -c 2 "$1" | od -An -tx1 | tr -d ' \n')" in fffe|feff) return 0 ;; *) return 1 ;; esac; }

if [ $# -gt 0 ]; then
  begriffe=("$@")
else
  if [ -z "$liste" ]; then
    if [ -f .scrub-terms ]; then
      liste=".scrub-terms"
    elif [ -n "${BRAIN_ROOT:-}" ] && [ -f "${BRAIN_ROOT}/.scrub-terms" ]; then
      liste="${BRAIN_ROOT}/.scrub-terms"
    fi
  fi
  if [ -n "$liste" ]; then
    if hat_nul "$liste"; then
      # UTF-16 (so schreibt Windows PowerShell 5.1 bei `>`): nur ASCII-Begriffe bleiben lesbar.
      echo "Hinweis: $liste ist UTF-16; gelesen werden nur ASCII-Begriffe. Besser als UTF-8 speichern." >&2
      leser() { tr -d '\000\377\376' < "$liste"; }
    else
      leser() { cat "$liste"; }
    fi
    # Kein mapfile: macOS liefert bash 3.2. CR, BOM und Leerraum an den Enden entfernen:
    # Listen aus Windows-Editoren; ein Begriff mit Leerzeichen am Ende träfe sonst nie.
    while IFS= read -r zeile || [ -n "$zeile" ]; do
      zeile="${zeile%$'\r'}"
      zeile="${zeile#$'\xEF\xBB\xBF'}"
      zeile="${zeile#"${zeile%%[![:space:]]*}"}"
      zeile="${zeile%"${zeile##*[![:space:]]}"}"
      case "$zeile" in ''|\#*) continue ;; esac
      begriffe+=("$zeile")
    done < <(leser)
  else
    echo "Keine Begriffe. Übergib sie als Argumente, nutze -f <datei> oder lege .scrub-terms an." >&2
    exit 2
  fi
fi
[ ${#begriffe[@]} -eq 0 ] && { echo "Begriffsliste ist leer." >&2; exit 2; }

# Die Begriffe gehen NUL-getrennt in eine Datei; scrub_zugang.py durchsucht in EINEM Lauf alle
# Dateien (Namen und Inhalt, UTF-16 als Text, Binärdateien übersprungen), dann den Verlauf.
# Wörtlich und ohne Beachtung der Groß-/Kleinschreibung: Ein Punkt in "acme.example" ist ein
# Punkt, kein Joker, und ein Sonderzeichen bricht nichts. (Früher lief je Datei und Begriff ein
# grep, unter Windows minutenlang.)
tmp=$(mktemp)
trap 'rm -f "$tmp"' EXIT
printf '%s\0' "${begriffe[@]}" > "$tmp"

treffer=0
ausgabe=$(git -c core.quotepath=off ls-files -z --cached --others --exclude-standard \
          | "$python_bin" "$zugang_py" --dateien --begriffe "$tmp"; echo "rc=$?")
ausgabe="${ausgabe//$'\r'/}"
rc="${ausgabe##*rc=}"
ausgabe="${ausgabe%rc=*}"
[ "$rc" -ge 2 ] && { echo "scrub_zugang.py ist abgestürzt (Exit $rc)." >&2; exit 2; }
anzahl=0; binaer=0; utf16=0
while IFS= read -r zeile; do
  case "$zeile" in
    "#STAT "*) read -r _ anzahl binaer utf16 <<< "$zeile" ;;
    "") ;;
    *) printf '%s\n' "$zeile"; treffer=1 ;;
  esac
done <<< "$ausgabe"

if [ "$historie" -eq 1 ]; then
  hist=$("$python_bin" "$zugang_py" --historie --begriffe "$tmp"; echo "rc=$?")
  hist="${hist//$'\r'/}"
  rc="${hist##*rc=}"
  hist="${hist%rc=*}"
  [ "$rc" -ge 2 ] && { echo "scrub_zugang.py --historie ist abgestürzt (Exit $rc)." >&2; exit 2; }
  if [ -n "$hist" ]; then
    printf '%s' "$hist"
    treffer=1
  fi
fi

[ "$binaer" -gt 0 ] && echo "Hinweis: $binaer Binärdatei(en) nicht durchsucht (nur der Dateiname wurde geprüft)."
[ "$utf16" -gt 0 ] && echo "Hinweis: $utf16 UTF-16-Datei(en) als Text gelesen."
if [ "$treffer" -eq 0 ]; then
  echo "sauber — $anzahl Dateien gegen ${#begriffe[@]} Begriff(e) geprüft"
  exit 0
fi
echo
echo "Treffer gefunden. Nicht pushen, bevor sie weg sind."
exit 1

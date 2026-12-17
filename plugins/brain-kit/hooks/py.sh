#!/bin/sh
# Startet ein Hook-Skript mit dem ersten funktionierenden Python.
#
#   bash "${CLAUDE_PLUGIN_ROOT}/hooks/py.sh" inject.py
#
# Es genügt `python` ODER `python3` (oder der Windows-Starter `py`). Ein Kandidat gilt
# nur, wenn er wirklich läuft und stdin durchreicht: unter Windows liegt oft ein
# `python3`-Platzhalter des Microsoft Store auf dem PATH, der existiert, aber nichts ausführt.
#
# Ein Hook darf nie eine Sitzung blockieren: Ohne Python und bei jedem Fehler endet das
# Skript mit Exit 0. stdin geht unverändert an das Hook-Skript durch.
case "$0" in
  */*) verzeichnis="${0%/*}" ;;
  *\\*) verzeichnis="${0%\\*}" ;;   # reiner Windows-Pfad ohne Schrägstrich
  *) verzeichnis="." ;;
esac
skript="$1"
shift
[ -n "$skript" ] || exit 0

# Ohne BRAIN_ROOT tut kein Hook etwas: dann gar nicht erst Python starten. Ein Python-Start
# kostet unter Windows mit pyenv-win über eine Sekunde, und UserPromptSubmit wartet darauf.
[ -n "${BRAIN_ROOT:-}" ] || exit 0

# Der gefundene Interpreter wird gemerkt (<BRAIN_ROOT>/.state/python), damit die Probe nur
# beim ersten Aufruf läuft statt vor jedem Hook (zwei Starts je Aufruf).
case "$BRAIN_ROOT" in
  "~"*) raum="$HOME${BRAIN_ROOT#\~}" ;;
  *) raum="$BRAIN_ROOT" ;;
esac
merk="$raum/.state/python"
if [ -f "$merk" ]; then
  gemerkt=$(cat "$merk" 2>/dev/null)
  if [ -n "$gemerkt" ] && command -v "$gemerkt" >/dev/null 2>&1; then
    "$gemerkt" "$verzeichnis/$skript" "$@"
    exit 0
  fi
fi

# `python` zuerst: unter Windows ist `python3` oft ein langsamer Shim (pyenv-win) oder ein
# Platzhalter, `python` antwortet in Zehntelsekunden.
for kandidat in python python3 py; do
  # Probe mit echtem stdin: Manche Starter (etwa ein Batch-Shim von pyenv-win) laufen,
  # reichen aber stdin nicht durch; der Hook bekäme dann leere Eingabe und täte lautlos
  # nichts. Ein Kandidat gilt nur, wenn er Version und stdin besteht.
  if command -v "$kandidat" >/dev/null 2>&1 \
     && printf 'x' | "$kandidat" -c "import sys; sys.exit(0 if sys.version_info >= (3, 9) and sys.stdin.read() == 'x' else 1)" >/dev/null 2>&1; then
    if [ -d "$raum" ]; then
      mkdir -p "$raum/.state" 2>/dev/null && printf '%s' "$kandidat" > "$merk" 2>/dev/null
    fi
    "$kandidat" "$verzeichnis/$skript" "$@"
    exit 0
  fi
done
exit 0

#!/usr/bin/env bash
# Agenttiympäristön alustus. Suojattu tiedosto: agentti ei muokkaa tätä (merge-botti jättää muutokset omistajalle).
#   --deps   asentaa riippuvuudet. Pilviympäristön (Claude, Codex) setup-skripti ajaa tämän, jolloin tulos välimuistiin.
#   --smoke  nopea savutesti: tulostaa "SMOKE OK ..." tai "SMOKE FAIL ..." ja virheen 20 viimeistä riviä.
set -uo pipefail
cd "$(dirname "$0")/.." || exit 2

case "${1:-}" in
  --deps)
    # agent-sandbox käyttää vain Pythonin standardikirjastoa: asennettavaa ei ole.
    python3 --version
    ;;
  --smoke)
    out=$(timeout 120 python3 -m unittest discover -s tests -t . 2>&1)
    rc=$?
    if [ "$rc" -eq 0 ]; then
      echo "SMOKE OK ($(printf '%s\n' "$out" | grep -Eo 'Ran [0-9]+ tests?' | head -n 1), $(git rev-parse --short HEAD 2>/dev/null || echo '?'))"
    else
      echo "SMOKE FAIL (exit $rc, $(git rev-parse --short HEAD 2>/dev/null || echo '?'))"
      printf '%s\n' "$out" | tail -n 20
    fi
    exit "$rc"
    ;;
  *)
    echo "Käyttö: $0 --deps | --smoke" >&2
    exit 2
    ;;
esac

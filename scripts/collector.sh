#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../backend"
unit=farsight-collector
python="$PWD/.venv/bin/python"
pause=.venv/farsight/collector.paused
action=${1:-status}
if (( $# )); then shift; fi
case "$action" in
    start)
        "$python" -m collector --validate "$@"
        for svc in farsight-redis farsight-worker; do
            systemctl --user is-active --quiet "$svc" || {
                echo "Start scripts/local-backend.sh first." >&2; exit 1;
            }
        done
        if systemctl --user is-active --quiet "$unit"; then
            echo "Already running. Use resume, or stop before changing options."; exit 1
        fi
        mkdir -p .venv/farsight
        printf 'run\n' > "$pause"
        systemd-run --user --collect --unit="$unit" --working-directory="$PWD" \
            --property=UMask=0077 --property=Type=exec "$python" -u -m collector "$@"
        ;;
    pause|resume)
        systemctl --user is-active --quiet "$unit" || { echo "Collector is stopped."; exit 1; }
        printf '%s\n' "$action" > "$pause"
        echo "$action requested. Already queued tasks will finish."
        ;;
    stop)
        if systemctl --user is-active --quiet "$unit"; then systemctl --user stop "$unit"; fi
        echo "Collector stopped. Already queued tasks will finish."
        ;;
    status)
        systemctl --user is-active "$unit" || true
        if [[ -f "$pause" && $(<"$pause") == pause ]]; then echo "Pause requested"; fi
        journalctl --user -u "$unit" --no-pager -o cat -n 10
        ;;
    logs) exec journalctl --user -u "$unit" -o cat -n 20 -f ;;
    help|-h|--help) "$python" -m collector --help ;;
    *) echo "Use start, pause, resume, stop, status, logs or help"; exit 2 ;;
esac

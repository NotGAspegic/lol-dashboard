#!/usr/bin/env bash
set -euo pipefail
umask 077
cd "$(dirname "$0")/oracle"
unit=farsight-oracle-watch
python="$PWD/.venv/bin/python"
action=${1:-status}
case "$action" in
    setup)
        [[ -x "$python" ]] || python3 -m venv .venv
        "$python" -c 'import oci' 2>/dev/null || "$python" -m pip install 'oci>=2.140,<3'
        exec "$python" watch.py setup
        ;;
    start|auto)
        if systemctl --user is-active --quiet "$unit"; then
            echo "Already watching Milan. Use stop before changing mode."
            exit 1
        fi
        interval=${2:-300}
        if ! [[ "$interval" =~ ^[1-9][0-9]{1,4}$ ]] || ((interval < 60 || interval > 86400)); then
            echo "Use a polling interval of 60 to 86400 seconds." >&2
            exit 2
        fi
        if [[ ! -x "$python" || ! -f "$HOME/.oci/farsight-config" ]]; then
            echo "Run ./scripts/oracle-watch.sh setup first." >&2
            exit 1
        fi
        mode=watch
        if [[ "$action" == auto ]]; then
            "$python" watch.py plan
            mode=auto
        else
            "$python" watch.py validate
        fi
        # The shell-specific interop socket disappears when its terminal exits.
        interop=${WSL_INTEROP:-}
        [[ ! -S /run/WSL/1_interop ]] || interop=/run/WSL/1_interop
        systemd-run --user --collect --unit="$unit" --working-directory="$PWD" \
            --setenv=WSL_INTEROP="$interop" --setenv=PATH="$PATH" \
            --property=UMask=0077 --property=Type=exec \
            "$python" -u watch.py "$mode" "$interval"
        echo "Milan mode $mode every $interval seconds. Check status for results."
        ;;
    stop)
        if systemctl --user is-active --quiet "$unit"; then systemctl --user stop "$unit"; fi
        echo "Monitor stopped."
        ;;
    status)
        systemctl --user is-active "$unit" || true
        if systemctl --user show "$unit" -p ExecStart 2>/dev/null | grep -q 'watch.py auto '; then
            echo "Mode: one-shot Ampere auto-launch (2/12 then 1/6)"
        fi
        if [[ -e "$HOME/.oci/farsight-launch" ]]; then
            echo "Launch lock present. Check Oracle Instances. Further launches blocked."
        fi
        journalctl --user -u "$unit" -n 8 --no-pager
        ;;
    logs) exec journalctl --user -u "$unit" -n 15 -f ;;
    check|test|plan)
        [[ -x "$python" ]] || { echo "Run ./scripts/oracle-watch.sh setup first."; exit 1; }
        exec "$python" watch.py "$action"
        ;;
    *) echo "Usage: ./scripts/oracle-watch.sh setup | test | check | plan | start [seconds] | auto [seconds] | status | logs | stop"; exit 2 ;;
esac

#!/usr/bin/env bash
# WSL with systemd. Run from any directory after installing backend/.venv.
set -euo pipefail
cd "$(dirname "$0")/../backend"
state="$PWD/.venv/farsight"
units=(farsight-beat farsight-worker farsight-click-worker farsight-api farsight-redis)

stop() {
    for unit in farsight-collector "${units[@]}"; do
        if systemctl --user is-active --quiet "$unit"; then
            systemctl --user stop "$unit"
        fi
    done
}

case "${1:-start}" in
    profiles) units=(farsight-click-worker farsight-api farsight-redis) ;;
    stop) stop; exit ;;
    restart) stop ;;
    status) systemctl --user list-units --all 'farsight-*'; exit ;;
    start) ;;
    *) echo "Usage: $0 [start|profiles|stop|restart|status]" >&2; exit 2 ;;
esac

umask 077
mkdir -p "$state"
bash ../scripts/admin-token.sh init
run() {
    local name="farsight-$1"
    local -a options=()
    if [[ $1 == worker || $1 == click-worker ]]; then
        # Notify Celery first so its pool can finish active imports before shutdown.
        options=(--property=KillMode=mixed --property=TimeoutStopSec=5min)
    elif [[ $1 == api ]]; then
        options=(--setenv="FARSIGHT_LOCAL_ADMIN_FILE=$state/admin.token")
    fi
    shift
    if ! systemctl --user is-active --quiet "$name"; then
        systemd-run --user --collect --unit="$name" --working-directory="$PWD" \
            --property=UMask=0077 --property=Type=exec "${options[@]}" "$@"
    fi
}

if ! systemctl --user is-active --quiet farsight-redis && redis-cli ping &>/dev/null; then
    echo "Port 6379 already has a Redis instance. Check it before starting Farsight." >&2
    exit 1
fi
run redis /usr/bin/redis-server --bind 127.0.0.1 --dir "$state" --appendonly yes
for _ in {1..30}; do
    if redis-cli ping 2>/dev/null | grep -q PONG; then break; fi
    sleep .2
done
systemctl --user is-active --quiet farsight-redis
redis-cli ping | grep -q PONG
run api "$PWD/.venv/bin/uvicorn" main:app --host 127.0.0.1 --port 8000
run click-worker "$PWD/.venv/bin/celery" -A worker.celery_app worker \
    -Q priority_ingestion,refresh -n 'click@%h' --concurrency=2 --loglevel=info
if [[ ${1:-start} != profiles ]]; then
    run worker "$PWD/.venv/bin/celery" -A worker.celery_app worker \
        -Q ingestion -n 'background@%h' --concurrency=1 --loglevel=info
    run beat "$PWD/.venv/bin/celery" -A worker.celery_app beat \
        --schedule="$state/beat" --loglevel=info
fi
for _ in {1..20}; do
    if curl -fs --max-time 2 http://127.0.0.1:8000/ >/dev/null; then break; fi
    sleep .5
done
curl -fsS --max-time 10 http://127.0.0.1:8000/health
echo
systemctl --user is-active "${units[@]}" | grep -cx active | grep -qx "${#units[@]}"

#!/usr/bin/env bash
# Lifecycle and model management for the Ollama container (Arc A770, Vulkan).
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"

if [[ -f .env ]]; then set -a; . ./.env; set +a; fi
CONTAINER="${CONTAINER_NAME:-ollama}"
API="http://localhost:${OLLAMA_PORT:-11434}"

info() { printf '\033[0;34m==>\033[0m %s\n' "$*"; }
die()  { printf '\033[0;31merror:\033[0m %s\n' "$*" >&2; exit 1; }

api_up() { curl -sf -m 3 "$API/api/version" >/dev/null; }
require_running() { api_up || die "Ollama API not answering at $API (./manage.sh start)"; }
# No -i: it would let docker read stdin, which swallows the rest of provision's model list.
ollama() { docker exec "$CONTAINER" ollama "$@" </dev/null; }

wait_for_api() {
    for _ in $(seq 1 30); do api_up && return 0; sleep 2; done
    die "Ollama API did not come up within 60s; check ./manage.sh logs"
}

cmd_start() {
    docker compose up -d --remove-orphans
    wait_for_api
    info "Ollama $(curl -s "$API/api/version" | sed 's/.*"version":"\([^"]*\)".*/\1/') at $API"
}

cmd_status() {
    docker compose ps
    if ! api_up; then info "API: not responding at $API"; return 1; fi
    info "API: $API, version $(curl -s "$API/api/version" | sed 's/.*"version":"\([^"]*\)".*/\1/')"
    info "GPU:"
    docker logs "$CONTAINER" 2>&1 | grep 'msg="inference compute"' | tail -1 \
        | sed -E 's/.*library=([^ ]*).*description="([^"]*)".*total="([^"]*)".*available="([^"]*)".*/    \2 (\1), \3 total, \4 free at start/' \
        || echo "    (no GPU discovery line in logs: running on CPU?)"
    info "Loaded models:"
    ollama ps
}

# Pull every model in models.txt.
cmd_provision() {
    require_running
    local model
    grep -v '^[[:space:]]*\(#\|$\)' models.txt | awk '{print $1}' | while read -r model; do
        info "pull $model"
        ollama pull "$model"
    done
}

# Recreate the container on the image tag in .env (bump OLLAMA_VERSION first).
cmd_update() {
    docker compose pull
    cmd_start
}

usage() {
    cat <<EOF
Usage: $0 <command> [args]

  start              Create/start the container and wait for the API
  stop               Stop and remove the container
  restart            stop + start
  status             Container, API version, GPU in use, loaded models
  logs               Follow container logs
  shell              bash inside the container
  update             Pull the image tag set in .env (OLLAMA_VERSION) and recreate

  provision          Pull every model listed in models.txt
  chat <model>       Interactive chat
  bench [args]       Run scripts/bench.py (see BENCHMARKS.md); args pass through
  ollama <args>      Any ollama CLI command in the container (list, pull, rm, ps, show ...)
EOF
}

case "${1:-}" in
    start)     cmd_start ;;
    stop)      docker compose down ;;
    restart)   docker compose down && cmd_start ;;
    status)    cmd_status ;;
    logs)      docker compose logs -f ;;
    shell)     docker exec -it "$CONTAINER" bash ;;
    update)    cmd_update ;;
    provision) cmd_provision ;;
    chat)      [[ -n "${2:-}" ]] || die "usage: $0 chat <model>"; require_running; docker exec -it "$CONTAINER" ollama run "$2" ;;
    bench)     shift; require_running; python3 -I scripts/bench.py --base "$API" "$@" ;;  # paths relative to repo root
    ollama)    shift; require_running; ollama "$@" ;;
    ""|-h|--help|help) usage ;;
    *)         usage; exit 1 ;;
esac

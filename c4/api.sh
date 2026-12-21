#!/usr/bin/env bash
# C4 network API, host wrapper (curveball: leaked API token, ADR-012). Run from Git Bash on the host (or any bash with
# Docker), like c4/pipeline.sh. The API itself runs inside the network container teras-c4 (c4/api.py, 127.0.0.1 only).
#
#   bash c4/api.sh start                 start the API in teras-c4 with the client secrets from c4/.env
#   bash c4/api.sh stop | restart
#   bash c4/api.sh status                GET /api/v1/health (settings hash, token lifetime, enabled clients)
#   bash c4/api.sh login CLIENT [--save FILE]  log in as CLIENT and print the token, or save it to FILE (a path inside
#                                        the container under /workspace/c4/build, mode 0600) and print only its ID
#   bash c4/api.sh run CLIENT STAGE      log in as CLIENT, then run STAGE (plan, verify, drift, apply) through the API
#   bash c4/api.sh token TOKEN STAGE     run STAGE with a given token (for example a leaked one), no login
#   bash c4/api.sh token-file FILE STAGE the same with the token read from FILE (inside the container), so it is on no
#                                        command line
#   bash c4/api.sh audit [N]             the last N lines (default 20) of the audit log, c4/build/api/audit.log
#
# Secrets: c4/.env (copy c4/.env.example; never commit it, .gitignore covers .env and .env.*). Each line NAME=VALUE.
# Only the variable NAMES go on the docker command line (docker exec -e NAME copies the value from this shell), so the
# values never appear in a process list or in this script's output.
# APPLY and DRIFT through the API need an approved intent first: bash c4/pipeline.sh approve.
# Environment: CONTAINER (default teras-c4). Exit codes: those of c4/api_client.py (0, 1, 2, 3); 2 = could not run.
set -u
cd "$(dirname "$0")/.." || exit 2
export MSYS_NO_PATHCONV=1
C=${CONTAINER:-teras-c4}
ENV_FILE=c4/.env

usage() {
    echo "usage: bash c4/api.sh start|stop|restart|status | login CLIENT [--save FILE] | run CLIENT STAGE | token TOKEN STAGE | token-file FILE STAGE | audit [N]" >&2
    exit 2
}

need_container() {
    if [ "$(docker container inspect -f '{{.State.Running}}' "$C" 2>/dev/null)" != true ]; then
        echo "ERROR: network container $C is not running (create it with: bash c4/bootstrap.sh)" >&2
        exit 2
    fi
}

SECRET_ARGS=()
load_secrets() {   # export each NAME=VALUE of c4/.env and collect "-e NAME" for docker exec
    SECRET_ARGS=()
    if [ ! -f "$ENV_FILE" ]; then
        echo "note: $ENV_FILE not found (copy c4/.env.example): every client is disabled, no login will work" >&2
        return
    fi
    local line name value
    while IFS= read -r line || [ -n "$line" ]; do
        line=${line%$'\r'}
        case "$line" in ''|'#'*) continue ;; esac
        name=${line%%=*}
        value=${line#*=}
        if ! printf '%s' "$name" | grep -Eq '^[A-Z][A-Z0-9_]*$'; then
            echo "ERROR: $ENV_FILE: not a NAME=VALUE line (NAME in capitals): ${name}" >&2
            exit 2
        fi
        export "$name=$value"
        SECRET_ARGS+=(-e "$name")
    done < "$ENV_FILE"
}

healthy() {
    docker exec -w /workspace "$C" python3 c4/api_client.py health >/dev/null 2>&1
}

start() {
    need_container
    if healthy; then
        echo "API already running in $C"
        docker exec -w /workspace "$C" python3 c4/api_client.py health
        return 0
    fi
    load_secrets
    docker exec -d -w /workspace "${SECRET_ARGS[@]}" "$C" \
        sh -c 'mkdir -p c4/build/api && exec python3 c4/api.py >> c4/build/api/server.log 2>&1' || exit 2
    local i
    for i in $(seq 1 20); do
        if healthy; then
            echo "API started in $C"
            docker exec -w /workspace "$C" python3 c4/api_client.py health
            return 0
        fi
        sleep 0.5
    done
    echo "ERROR: the API did not answer within 10 s; see c4/build/api/server.log" >&2
    tail -n 5 c4/build/api/server.log 2>/dev/null >&2
    exit 2
}

stop() {
    need_container
    if docker exec "$C" pkill -f "python3 c4/api.py"; then
        echo "API stopped in $C"
    else
        echo "API was not running in $C"
    fi
}

stage_ok() {
    case "$1" in plan|verify|drift|apply) ;; *) echo "ERROR: STAGE must be plan, verify, drift or apply" >&2; exit 2 ;; esac
}

case "${1:-}" in
    start)   [ $# -eq 1 ] || usage; start ;;
    stop)    [ $# -eq 1 ] || usage; stop ;;
    restart) [ $# -eq 1 ] || usage; stop; start ;;
    status)  [ $# -eq 1 ] || usage; need_container; docker exec -w /workspace "$C" python3 c4/api_client.py health ;;
    login)   { [ $# -eq 2 ] || { [ $# -eq 4 ] && [ "$3" = --save ]; }; } || usage; need_container; load_secrets
             docker exec -w /workspace "${SECRET_ARGS[@]}" "$C" python3 c4/api_client.py login "${@:2}" ;;
    run)     [ $# -eq 3 ] || usage; stage_ok "$3"; need_container; load_secrets
             docker exec -w /workspace "${SECRET_ARGS[@]}" "$C" python3 c4/api_client.py call "$3" --login "$2" ;;
    token)   [ $# -eq 3 ] || usage; stage_ok "$3"; need_container
             docker exec -w /workspace "$C" python3 c4/api_client.py call "$3" --token "$2" ;;
    token-file) [ $# -eq 3 ] || usage; stage_ok "$3"; need_container
             docker exec -w /workspace "$C" python3 c4/api_client.py call "$3" --token-file "$2" ;;
    audit)   [ $# -le 2 ] || usage; n=${2:-20}
             if [ -f c4/build/api/audit.log ]; then tail -n "$n" c4/build/api/audit.log; else echo "no audit log yet"; fi ;;
    *)       usage ;;
esac

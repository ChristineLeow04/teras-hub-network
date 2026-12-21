#!/usr/bin/env bash
# C4 host wrapper: run one pipeline stage from the host (Git Bash on Windows, or any bash with Docker).
#
#   bash c4/pipeline.sh check                 CHECK the intent (c1/intent/teras-hub.yaml)
#   bash c4/pipeline.sh render                CHECK, then RENDER into c4/build/
#   bash c4/pipeline.sh plan                  CHECK, RENDER, then PLAN against the live network (read-only)
#   bash c4/pipeline.sh apply [--reviewed]    the guard, CHECK, RENDER, then APPLY (writes the planned changes)
#   bash c4/pipeline.sh verify                CHECK, RENDER, then VERIFY (C2/C3 tests, OVS checks, PLAN last)
#   bash c4/pipeline.sh drift                 the guard, CHECK, RENDER, then DRIFT (report only: committed intent vs live)
#   bash c4/pipeline.sh approve               curveball (ADR-012): approve the committed intent for the network API.
#                                             Host only (git): copies every file of c1/intent and c1/yang at HEAD into
#                                             c4/build/approved/<commit>/ and writes their SHA-256 to
#                                             c4/build/approved/approved.json. The API runs APPLY and DRIFT only while
#                                             the files on disk are exactly these (c4/api_auth.py check_approval).
#   INTENT=c1/tests/bad-fail-mode-standalone.yaml bash c4/pipeline.sh check
#
# What it does:
#   1. Committed-intent guard (ADR-004): reads the Git commit and whether c1/intent, c1/yang and INTENT
#      have uncommitted changes, and passes COMMIT and INTENT_CLEAN into the container. Git runs here
#      on the host, not in the image. CHECK, RENDER, PLAN and VERIFY only print them; APPLY and DRIFT refuse
#      without them.
#   2. check, render: runs c4/run.sh <stage> in a throwaway container from the pipeline image, with no network
#      (--network none) and --pull never (the image is built locally by c4/bootstrap.sh, never downloaded).
#      The repo is mounted read-only; only c4/build/ is writable, so a stage cannot write anywhere else
#      (never into c2/ or c3/).
#      plan, apply, verify, drift: run c4/run.sh <stage> in the network container (docker exec teras-c4, design N8),
#      which bootstrap created with the same mounts. If that container is not running: exit 2.
#
# Environment: INTENT (default c1/intent/teras-hub.yaml, relative to the repo root),
#              IMAGE (default teras-hub-runner:1), CONTAINER (default teras-c4).
# Exit codes: 0 success / no changes, 1 rejected / refused / failed, 2 could not run, 3 changes pending
# (PLAN), drift found (DRIFT), or unexpected objects (PLAN, DRIFT; APPLY: applied, unexpected objects
# remain). A Docker failure (no daemon,
# image missing: docker exits 125-127) is 2.
set -u
cd "$(dirname "$0")/.." || exit 2

INTENT=${INTENT:-c1/intent/teras-hub.yaml}
IMAGE=${IMAGE:-teras-hub-runner:1}
CONTAINER=${CONTAINER:-teras-c4}

case "$#:${1:-}:${2:-}" in
    1:check:|1:render:|1:plan:|1:apply:|1:verify:|1:drift:|1:approve:|2:apply:--reviewed) STAGE=$1; shift ;;
    *) echo "usage: bash c4/pipeline.sh check|render|plan|verify|drift|approve | bash c4/pipeline.sh apply [--reviewed]" >&2; exit 2 ;;
esac
case "$INTENT" in
    /*|*..*) echo "ERROR: INTENT must be a path inside the repo, relative to its root: $INTENT" >&2; exit 2 ;;
esac

# 1. Committed-intent guard.
COMMIT=$(git rev-parse --short HEAD 2>/dev/null) || COMMIT=""
if [ -n "$COMMIT" ] && [ -z "$(git status --porcelain -- c1/intent c1/yang "$INTENT" 2>/dev/null)" ]; then
    INTENT_CLEAN=yes
else
    INTENT_CLEAN=no
fi

# Curveball (ADR-012): approve the committed intent for the network API. Runs here on the host, where git is.
if [ "$STAGE" = approve ]; then
    if [ -z "$COMMIT" ] || [ "$INTENT_CLEAN" != yes ] || [ "$INTENT" != c1/intent/teras-hub.yaml ]; then
        echo "APPROVE REFUSED (exit 1): commit c1/intent and c1/yang first, with the default intent" >&2
        echo "  (commit: ${COMMIT:-none}, intent clean: $INTENT_CLEAN, intent: $INTENT)" >&2
        exit 1
    fi
    APPROVED=c4/build/approved
    rm -rf "$APPROVED" && mkdir -p "$APPROVED/$COMMIT" || exit 2
    entries=""
    for f in $(git ls-files -- c1/intent c1/yang); do
        mkdir -p "$APPROVED/$COMMIT/$(dirname "$f")" || exit 2
        git show "HEAD:$f" > "$APPROVED/$COMMIT/$f" || exit 2
        copy=$(sha256sum < "$APPROVED/$COMMIT/$f" | cut -d' ' -f1)
        disk=$(sha256sum < "$f" | cut -d' ' -f1)
        if [ "$copy" != "$disk" ]; then
            echo "APPROVE REFUSED (exit 1): $f on disk differs from HEAD (line endings? see CLAUDE.md .gitattributes)" >&2
            rm -rf "$APPROVED"
            exit 1
        fi
        entries="$entries${entries:+,}
    \"$f\": \"$copy\""
        echo "  approved $f  sha256 $copy"
    done
    printf '{\n  "commit": "%s",\n  "approved_at": "%s",\n  "files": {%s\n  }\n}\n' \
        "$COMMIT" "$(date -u '+%Y-%m-%dT%H:%M:%SZ')" "$entries" > "$APPROVED/approved.json" || exit 2
    echo "APPROVE OK: commit $COMMIT approved for the API ($APPROVED/approved.json)"
    exit 0
fi

# 2. Run the stage. MSYS_NO_PATHCONV=1 stops Git Bash rewriting /workspace; pwd -W gives the
#    Windows form of the path (on Linux and macOS, plain pwd is used).
export MSYS_NO_PATHCONV=1
W="$(pwd -W 2>/dev/null || pwd)"
mkdir -p c4/build
if [ "$STAGE" = plan ] || [ "$STAGE" = apply ] || [ "$STAGE" = verify ] || [ "$STAGE" = drift ]; then
    running=$(docker container inspect -f '{{.State.Running}}' "$CONTAINER" 2>/dev/null)
    if [ "$running" != true ]; then
        echo "ERROR: network container $CONTAINER is not running (create it with: bash c4/bootstrap.sh)" >&2
        exit 2
    fi
    docker exec -w /workspace \
        -e COMMIT="$COMMIT" -e INTENT_CLEAN="$INTENT_CLEAN" -e INTENT="$INTENT" \
        "$CONTAINER" sh c4/run.sh "$STAGE" "$@"
else
    docker run --rm --pull never --network none \
        -v "$W:/workspace:ro" -v "$W/c4/build:/workspace/c4/build" -w /workspace \
        -e COMMIT="$COMMIT" -e INTENT_CLEAN="$INTENT_CLEAN" -e INTENT="$INTENT" \
        "$IMAGE" sh c4/run.sh "$STAGE"
fi
rc=$?
case "$rc" in
    0|1|2|3) exit "$rc" ;;
    *) echo "ERROR: docker could not run the stage (exit $rc); reporting 2 (could not run)" >&2; exit 2 ;;
esac

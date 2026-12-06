#!/usr/bin/env bash
# C4 host wrapper: run one pipeline stage from the host (Git Bash on Windows, or any bash with Docker).
#
#   bash c4/pipeline.sh check                 CHECK the intent (c1/intent/teras-hub.yaml)
#   bash c4/pipeline.sh render                CHECK, then RENDER into c4/build/
#   INTENT=c1/tests/bad-fail-mode-standalone.yaml bash c4/pipeline.sh check
#
# What it does:
#   1. Committed-intent guard (ADR-004): reads the Git commit and whether c1/intent, c1/yang and INTENT
#      have uncommitted changes, and passes COMMIT and INTENT_CLEAN into the container. Git runs here
#      on the host, not in the image. CHECK and RENDER only print them; APPLY (later) refuses without them.
#   2. Runs c4/run.sh <stage> in a throwaway container from the pipeline image, with no network
#      (--network none) and --pull never (the image is built locally by c4/bootstrap.sh, never downloaded).
#      The repo is mounted read-only; only c4/build/ is writable, so a stage
#      cannot write anywhere else (never into c2/ or c3/).
# CHECK and RENDER do not need the network container (c4/bootstrap.sh); later stages will use it.
#
# Environment: INTENT (default c1/intent/teras-hub.yaml, relative to the repo root),
#              IMAGE (default teras-hub-runner:1).
# Exit codes: 0 success / no changes, 1 rejected / refused / failed, 2 could not run, 3 changes pending
# or drift (PLAN and DRIFT only). A Docker failure (no daemon, image missing: docker exits 125-127) is 2.
set -u
cd "$(dirname "$0")/.." || exit 2

INTENT=${INTENT:-c1/intent/teras-hub.yaml}
IMAGE=${IMAGE:-teras-hub-runner:1}

case "${1:-}" in
    check|render) STAGE=$1 ;;
    *) echo "usage: bash c4/pipeline.sh check|render" >&2; exit 2 ;;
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

# 2. Run the stage. MSYS_NO_PATHCONV=1 stops Git Bash rewriting /workspace; pwd -W gives the
#    Windows form of the path (on Linux and macOS, plain pwd is used).
export MSYS_NO_PATHCONV=1
W="$(pwd -W 2>/dev/null || pwd)"
mkdir -p c4/build
docker run --rm --pull never --network none \
    -v "$W:/workspace:ro" -v "$W/c4/build:/workspace/c4/build" -w /workspace \
    -e COMMIT="$COMMIT" -e INTENT_CLEAN="$INTENT_CLEAN" -e INTENT="$INTENT" \
    "$IMAGE" sh c4/run.sh "$STAGE"
rc=$?
case "$rc" in
    0|1|2|3) exit "$rc" ;;
    *) echo "ERROR: docker could not run the stage (exit $rc); reporting 2 (could not run)" >&2; exit 2 ;;
esac

#!/usr/bin/env bash
# C4 bootstrap: build the pipeline image and (re)create the network container from it.
# Run on the host (Git Bash on Windows, or any bash with Docker), from anywhere in the repo:
#
#   bash c4/bootstrap.sh                      container teras-c4
#   CONTAINER=my-name bash c4/bootstrap.sh    another name
#
# Steps:
#   1. docker build --provenance=false -t teras-hub-runner:1 c4/runner (all C2/C3/C1 tools are in the image:
#      no apk add at runtime).
#   2. If a container with that name exists: remove it ONLY if it carries this script's label
#      (teras-hub.managed-by=c4-bootstrap). A container without the label (for example a teammate's
#      teras-c2) is never removed or replaced: the script stops instead.
#   3. Create the container: privileged (network namespaces), --network none (nothing is downloaded at
#      runtime), repo mounted read-only at /workspace with only c4/build/ writable.
#   4. Build the network with C2's bootstrap scripts, then apply C3 Way 2 with C3's documented command
#      (STATEFUL=1). This is the starting point; from a later milestone, APPLY takes over C3's part
#      using c4/build/ (policy.env, apply.env).
#   5. Curveball (ADR-012): start the network API in the container (bash c4/api.sh start, secrets from c4/.env).
#      It has no settings until the first "bash c4/pipeline.sh apply" installs them from the intent.
# Every command is printed before it runs ("+ ..."). Stops at the first failure (exit 1).
set -u
cd "$(dirname "$0")/.." || exit 2

CONTAINER=${CONTAINER:-teras-c4}
IMAGE=${IMAGE:-teras-hub-runner:1}
LABEL_KEY=teras-hub.managed-by
LABEL_VALUE=c4-bootstrap

export MSYS_NO_PATHCONV=1                # stop Git Bash rewriting /workspace
W="$(pwd -W 2>/dev/null || pwd)"         # Windows form of the repo path under Git Bash

step() {  # step <command...>: print it, run it, stop on failure
    echo "+ $*"
    "$@" || { rc=$?; echo "BOOTSTRAP FAILED (exit $rc) at: $*"; exit 1; }
}
inside() {  # inside <shell command>: run it in the container from /workspace
    step docker exec "$CONTAINER" sh -c "$1"
}

echo "== 1. Build the pipeline image"
# --provenance=false: without it, buildx adds a provenance attestation with a new timestamp on every
# build, so the image ID changes even when every layer comes from the cache (seen 2026-12-06).
step docker build -q --provenance=false -t "$IMAGE" c4/runner

echo "== 2. Container $CONTAINER"
if docker container inspect "$CONTAINER" >/dev/null 2>&1; then
    label=$(docker container inspect -f "{{ index .Config.Labels \"$LABEL_KEY\" }}" "$CONTAINER")
    if [ "$label" != "$LABEL_VALUE" ]; then
        echo "STOP: container $CONTAINER exists and was not created by c4/bootstrap.sh"
        echo "      (label $LABEL_KEY is '${label}', not '$LABEL_VALUE'). It was not touched."
        echo "      Use another name: CONTAINER=<name> bash c4/bootstrap.sh"
        exit 1
    fi
    echo "$CONTAINER exists and carries $LABEL_KEY=$LABEL_VALUE: removing it to rebuild from the repo."
    step docker rm -f "$CONTAINER"
fi
mkdir -p c4/build
step docker run -dit --pull never --name "$CONTAINER" --label "$LABEL_KEY=$LABEL_VALUE" --privileged --network none \
    -v "$W:/workspace:ro" -v "$W/c4/build:/workspace/c4/build" -w /workspace "$IMAGE" sh

echo "== 3. Build the network (C2), then the access policy (C3 Way 2)"
inside "sh c2/setup_underlay.sh && sh c2/setup_overlays.sh"
inside "STATEFUL=1 sh c3/way2-openflow/apply.sh"

echo "== 4. Start the network API (curveball, ADR-012)"
CONTAINER="$CONTAINER" bash c4/api.sh start || exit 1

echo "BOOTSTRAP OK: container $CONTAINER, image $IMAGE"

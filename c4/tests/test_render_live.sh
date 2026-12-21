#!/usr/bin/env bash
# C4 M2 test: the routes RENDER produces are the routes the live network has (read-only).
# Host side (Git Bash, or any bash with Docker), with the network container running (c4/bootstrap.sh):
#   bash c4/tests/test_render_live.sh            (CONTAINER=<name> for another container)
#
# 1. bash c4/pipeline.sh render (CHECK + RENDER into c4/build/).
# 2. For every (namespace, destination) in c4/build/routes: "ip -n <ns> route show <dest>" in the container
#    must have exactly as many routes as RENDER lists, and for each rendered route a live route with the
#    same gateway and metric (no metric in the file = no "metric" in the live route).
# Only lists routes; changes nothing in the network. This is not PLAN (M3): it checks RENDER against
# the network C2 built, so we know the rendered file is right before PLAN compares them.
# Exit code: 0 if every route matched, 1 if any did not, 2 if it could not run.
set -u
cd "$(dirname "$0")/../.." || exit 2
C=${CONTAINER:-teras-c4}
PASS=0
FAIL=0

bash c4/pipeline.sh render > /dev/null || { echo "ERROR: bash c4/pipeline.sh render failed"; exit 2; }
docker exec "$C" true 2>/dev/null || { echo "ERROR: container $C is not running (bash c4/bootstrap.sh)"; exit 2; }
echo "Rendered routes (c4/build/routes):"
grep -v '^#' c4/build/routes | sed 's/^/    | /'
echo

grep -v '^#' c4/build/routes | awk '{print $1, $2}' | sort -u | while read -r ns dest; do
    want=$(grep -v '^#' c4/build/routes | awk -v n="$ns" -v d="$dest" '$1 == n && $2 == d')
    live=$(docker exec "$C" ip -n "$ns" route show "$dest")
    nwant=$(printf '%s\n' "$want" | grep -c .)
    nlive=$(printf '%s\n' "$live" | grep -c .)
    why=""
    [ "$nwant" -eq "$nlive" ] || why="$why $nlive live route(s), $nwant rendered;"
    while read -r _ns _dest _via gw _m metric; do
        if [ -n "$metric" ]; then
            printf '%s\n' "$live" | grep -Eq "via $gw .*metric $metric( |\$)" || why="$why no live route via $gw metric $metric;"
        else
            printf '%s\n' "$live" | grep "via $gw " | grep -vq "metric" || why="$why no live route via $gw without a metric;"
        fi
    done <<< "$want"
    if [ -z "$why" ]; then
        echo "PASS $ns $dest: $nwant route(s) match"
    else
        echo "FAIL $ns $dest:$why"
    fi
    printf '%s\n' "$live" | sed 's/^/    | live: /'
done > c4/build/test-render-live.out
cat c4/build/test-render-live.out
PASS=$(grep -c '^PASS' c4/build/test-render-live.out)
FAIL=$(grep -c '^FAIL' c4/build/test-render-live.out)
echo
echo "SUMMARY: PASS $PASS / FAIL $FAIL"
[ "$FAIL" -eq 0 ] && [ "$PASS" -gt 0 ]

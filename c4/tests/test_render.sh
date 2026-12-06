#!/bin/sh
# C4 M2 tests for RENDER (c4/render.py), static: no network needed. Compares what RENDER produces from
# the intent with what C2 and C3 use today, read straight from their files (read only).
#   1. policy.env: the same keys as c3/policy.env (keys read from C3's file), and the same value for each,
#      compared after the shell has read both files (C3's file has comments, so bytes cannot be compared).
#   2. routes: the same set as the "ip -n NS route replace DEST via GW [metric N]" lines in
#      c2/setup_underlay.sh (8 lines today; the count is checked so a change in C2 is noticed).
#   3. apply.env: exactly IMPLEMENTATION=openflow and STATEFUL=1 (the intent has implementation: openflow and
#      stateful: true; C3's documented command is STATEFUL=1 sh c3/way2-openflow/apply.sh).
#   4. Same intent twice: byte-identical files (all 7, including the M3 desired state and comparison files).
#   5. Intent with the two paths swapped (r2 primary 100, r1 backup 200): only the four VTEP route metrics change.
#   6. Intent with TCP 23 added to building-iot: only IOT_ALLOWED_TCP_PORTS changes ("23 554").
#   7. Intent with a second restricted tenant: refused, nothing written. (If CHECK rejects it first, that is
#      reported; RENDER's own refusal is unit-tested in c4/tests/test_render_rules.py.)
#   8. OUTDIR outside c4/build is refused (exit 2); c3/policy.env is unchanged (sha256 before and after).
# Writes only to c4/build/test-render/ (removed and re-created on every run). Run in the pipeline image:
#   docker run --rm --network none -v "${PWD}:/workspace:ro" -v "${PWD}/c4/build:/workspace/c4/build" \
#       -w /workspace teras-hub-runner:1 sh c4/tests/test_render.sh
# Exit code: 0 if every test behaved as expected, 1 otherwise.
export PYTHONDONTWRITEBYTECODE=1
T=c4/build/test-render
INTENT=c1/intent/teras-hub.yaml
PASS=0
FAIL=0
ok()   { PASS=$((PASS + 1)); echo "PASS $1"; }
bad()  { FAIL=$((FAIL + 1)); echo "FAIL $1"; }
show() { printf '%s\n' "$1" | sed 's/^/    | /'; }

rm -rf "$T" && mkdir -p "$T" || { echo "ERROR: cannot write $T (is c4/build mounted writable?)"; exit 2; }
c3_sum_before=$(sha256sum c3/policy.env)

render_to() {  # render_to <intent> <dir>: run render.py, keep its output in <dir>.log
    mkdir -p "$2"
    python3 c4/render.py "$1" "$2" > "$2.log" 2>&1
}
c3_keys() { sed -n 's/^\([A-Z_][A-Z0-9_]*\)=.*/\1/p' c3/policy.env; }   # keys in C3's file, in its order
keys_of() { sed -n 's/^\([A-Z_][A-Z0-9_]*\)=.*/\1/p' "$1" | sort; }
values_of() {  # values_of <env file>: "KEY=value" for each of C3's keys, as the shell reads them
    sh -c 'f=$1; shift; . "$f"; for k in "$@"; do eval "v=\${$k-UNSET}"; printf "%s=%s\n" "$k" "$v"; done' _ "$1" $(c3_keys)
}
routes_of() { grep -v '^#' "$1" | sort; }                               # rendered routes, sorted
c2_routes() {  # C2's route lines as "<ns> <dest> via <gw> [metric <n>]", sorted
    sed -n 's/^ip -n \([^ ]*\) route replace \(.*\)$/\1 \2/p' c2/setup_underlay.sh | tr -s ' ' | sed 's/ *$//' | sort
}

# Render the real intent.
if render_to "$INTENT" "$T/real"; then ok "render $INTENT: exit 0"; else bad "render $INTENT failed"; show "$(cat "$T/real.log")"; fi

# 1. policy.env against c3/policy.env.
if [ "$(keys_of "$T/real/policy.env")" = "$(c3_keys | sort)" ]; then
    ok "policy.env has exactly C3's keys: $(c3_keys | tr '\n' ' ')"
else
    bad "policy.env keys differ from c3/policy.env"; show "rendered: $(keys_of "$T/real/policy.env" | tr '\n' ' ')"
fi
if [ "$(values_of "$T/real/policy.env")" = "$(values_of c3/policy.env)" ]; then
    ok "policy.env values equal c3/policy.env:"; show "$(values_of "$T/real/policy.env")"
else
    bad "policy.env values differ from c3/policy.env"
    show "$(diff "$T/real/policy.env" c3/policy.env)"
fi

# 2. routes against c2/setup_underlay.sh.
n=$(c2_routes | wc -l)
[ "$n" -eq 8 ] && ok "c2/setup_underlay.sh has 8 route lines" || bad "c2/setup_underlay.sh has $n route lines (expected 8)"
if [ "$(routes_of "$T/real/routes")" = "$(c2_routes)" ]; then
    ok "routes equal C2's route lines:"; show "$(c2_routes)"
else
    bad "routes differ from C2's (- rendered, + C2)"
    routes_of "$T/real/routes" > "$T/r.txt"; c2_routes > "$T/c.txt"; show "$(diff "$T/r.txt" "$T/c.txt")"
fi

# 3. apply.env.
want_apply='IMPLEMENTATION=openflow
STATEFUL=1'
if [ "$(grep -v '^#' "$T/real/apply.env")" = "$want_apply" ]; then ok "apply.env is exactly IMPLEMENTATION=openflow, STATEFUL=1"
else bad "apply.env is not exactly IMPLEMENTATION=openflow, STATEFUL=1"; show "$(cat "$T/real/apply.env")"; fi

# 4. Same intent twice.
render_to "$INTENT" "$T/again"
same=yes
for f in policy.env apply.env routes desired-state.json ovs-iot.flows nft/vtep-a.c3_underlay.json nft/vtep-b.c3_underlay.json; do cmp -s "$T/real/$f" "$T/again/$f" || same="no ($f differs)"; done
[ "$same" = yes ] && ok "two renders of the same intent are byte-identical" || bad "two renders differ: $same"

# Changed copies of the intent (written with PyYAML into $T; IP addresses stay strings).
mutate() {  # mutate <out.yaml> <python statements on d>
    python3 - "$INTENT" "$1" "$2" <<'PY'
import sys, yaml
src, out, code = sys.argv[1:4]
d = yaml.safe_load(open(src))
exec(code)
yaml.safe_dump(d, open(out, "w"), sort_keys=False, default_flow_style=False)
PY
}

# 5. Paths swapped.
mutate "$T/swapped.yaml" '
for p in d["underlay"]["path"]:
    p["role"], p["metric"] = ("backup", 200) if p["name"] == "r1" else ("primary", 100)'
if render_to "$T/swapped.yaml" "$T/swapped"; then
    want=$(c2_routes | sed -e 's/metric 100$/metric X/' -e 's/metric 200$/metric 100/' -e 's/metric X$/metric 200/' | sort)
    changed=$(routes_of "$T/real/routes" > "$T/a.txt"; routes_of "$T/swapped/routes" > "$T/b.txt"; diff "$T/a.txt" "$T/b.txt" | grep -c '^[-+][a-z]')
    if [ "$(routes_of "$T/swapped/routes")" = "$want" ] && \
       [ "$(values_of "$T/real/policy.env")" = "$(values_of "$T/swapped/policy.env")" ]; then
        ok "paths swapped: VTEP metrics swapped, router routes and policy.env unchanged ($changed changed route lines)"
        show "$(diff "$T/a.txt" "$T/b.txt")"
    else
        bad "paths swapped: unexpected output"; show "$(cat "$T/swapped/routes")"
    fi
else
    bad "paths swapped: render failed"; show "$(cat "$T/swapped.log")"
fi

# 6. TCP 23 added.
mutate "$T/telnet.yaml" '
d["access-policy"]["restricted-tenant"][0]["allow"].append({"name": "telnet", "protocol": "tcp", "port": 23})'
if render_to "$T/telnet.yaml" "$T/telnet"; then
    values_of "$T/real/policy.env" > "$T/a.txt"; values_of "$T/telnet/policy.env" > "$T/b.txt"
    d=$(diff "$T/a.txt" "$T/b.txt" | grep '^[-+][A-Z]')   # BusyBox diff: unified format
    expected='-IOT_ALLOWED_TCP_PORTS=554
+IOT_ALLOWED_TCP_PORTS=23 554'
    if [ "$d" = "$expected" ] && [ "$(routes_of "$T/real/routes")" = "$(routes_of "$T/telnet/routes")" ]; then
        ok "TCP 23 added: only IOT_ALLOWED_TCP_PORTS changed, routes unchanged"; show "$d"
    else
        bad "TCP 23 added: unexpected difference"; show "$d"
    fi
else
    bad "TCP 23 added: render failed"; show "$(cat "$T/telnet.log")"
fi

# 7. A second restricted tenant.
mutate "$T/two-restricted.yaml" '
d["access-policy"]["restricted-tenant"].append({"tenant": "startup", "allow": [
    {"name": "arp", "protocol": "arp"}, {"name": "icmp", "protocol": "icmp"}]})'
render_to "$T/two-restricted.yaml" "$T/two-restricted"; rc=$?
log=$(cat "$T/two-restricted.log")
written=$(ls "$T/two-restricted" | wc -l)
case "$log" in
    *"RENDER REFUSED: exactly 1 restricted tenant is supported"*)
        [ "$rc" -eq 1 ] && [ "$written" -eq 0 ] && ok "two restricted tenants: refused by RENDER (exit 1), nothing written" \
            || bad "two restricted tenants: refused but exit $rc, $written file(s) written" ;;
    *"RENDER REFUSED"*"not YANG-valid"*|*"RENDER REFUSED"*"semantic"*)
        [ "$rc" -eq 1 ] && [ "$written" -eq 0 ] && ok "two restricted tenants: rejected by the C1 gate inside RENDER (exit 1), nothing written" \
            || bad "two restricted tenants: rejected but exit $rc, $written file(s) written" ;;
    *) bad "two restricted tenants: not refused (exit $rc)" ;;
esac
show "$log"

# 8. Output only inside c4/build; C3's file untouched.
out=$(python3 c4/render.py "$INTENT" /tmp/render-out 2>&1); rc=$?
[ "$rc" -eq 2 ] && [ ! -e /tmp/render-out ] && ok "OUTDIR /tmp/render-out refused (exit 2), nothing written" \
    || { bad "OUTDIR outside c4/build: exit $rc"; show "$out"; }
out=$(python3 c4/render.py "$INTENT" c3 2>&1); rc=$?
[ "$rc" -eq 2 ] && ok "OUTDIR c3 refused (exit 2)" || { bad "OUTDIR c3: exit $rc"; show "$out"; }
[ "$(sha256sum c3/policy.env)" = "$c3_sum_before" ] && ok "c3/policy.env unchanged: $c3_sum_before" \
    || bad "c3/policy.env changed"

echo
echo "SUMMARY: PASS $PASS / FAIL $FAIL"
[ "$FAIL" -eq 0 ]

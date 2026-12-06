#!/bin/sh
# C4 M1 tests for CHECK (c4/check.sh and c4/run.sh check). Static: no network needed.
#   1. The real intent and c1/tests/good.yaml pass ("CHECK OK", exit 0).
#   2. Every c1/tests/bad-*.yaml stops at step 1/3 (YANG) with exit 1, the output contains every
#      "# expect:" text of the file (whitespace squeezed, as c1/tests/run_tests.sh does), and step 2 never runs.
#   3. Every c1/tests/semantic/bad-*.yaml passes step 1, stops at step 2/3 (semantic) with exit 1,
#      and the output names the file's "# expect: [rule-id]".
#   4. run.sh prints the commit and intent-clean values it was given, and "MISSING" when they are absent.
#   5. A missing intent file gives exit 2 (could not run), not 1.
#   6. (M3) The real intent with implementation: nftables passes steps 1-2 and stops at step 3/3 (support)
#      with [openflow-only] and exit 1. The changed copy is written to /tmp inside the container only.
# Run it in the pipeline image from the repo root (the repo can be read-only):
#   docker run --rm --network none -v "${PWD}:/workspace:ro" -w /workspace teras-hub-runner:1 sh c4/tests/test_check.sh
# Exit code: 0 if every test behaved as expected, 1 otherwise.
export PYTHONDONTWRITEBYTECODE=1
PASS=0
FAIL=0
ok()   { PASS=$((PASS + 1)); echo "PASS $1"; }
bad()  { FAIL=$((FAIL + 1)); echo "FAIL $1"; }
show() { printf '%s\n' "$1" | sed 's/^/    | /'; }
norm() { printf '%s' "$1" | tr -s '[:space:]' ' '; }

# 1. Accepted.
for f in c1/intent/teras-hub.yaml c1/tests/good.yaml; do
    out=$(sh c4/check.sh "$f" 2>&1); rc=$?
    case "$out" in
        *"CHECK OK: $f"*) [ "$rc" -eq 0 ] && ok "$f: accepted (exit 0)" || bad "$f: CHECK OK printed but exit $rc" ;;
        *) bad "$f: must be accepted, got exit $rc"; show "$out" ;;
    esac
done

# 2. Rejected by YANG at step 1.
for f in c1/tests/bad-*.yaml; do
    out=$(sh c4/check.sh "$f" 2>&1); rc=$?
    flat=$(norm "$out")
    why=""
    [ "$rc" -eq 1 ] || why="$why exit $rc (expected 1);"
    case "$out" in *"CHECK FAILED at step 1/3 (YANG)"*) ;; *) why="$why no 'CHECK FAILED at step 1/3 (YANG)';" ;; esac
    case "$out" in *"CHECK 2/3"*) why="$why step 2 ran after a YANG failure;" ;; esac
    pats=$(sed -n 's/^# expect: //p' "$f")
    [ -n "$pats" ] || why="$why the file has no '# expect:' line;"
    while IFS= read -r p; do
        [ -n "$p" ] || continue
        p=$(norm "$p")
        case "$flat" in *"$p"*) ;; *) why="$why missing expect text [$p];" ;; esac
    done <<END
$pats
END
    if [ -z "$why" ]; then ok "$f: stopped at YANG (exit 1) with its expect text"; else bad "$f:$why"; show "$out"; fi
done

# 3. Rejected by a semantic rule at step 2.
for f in c1/tests/semantic/bad-*.yaml; do
    out=$(sh c4/check.sh "$f" 2>&1); rc=$?
    rule=$(sed -n 's/^# expect: *\(\[[a-z0-9-]*\]\) *$/\1/p' "$f" | head -n 1)
    why=""
    [ -n "$rule" ] || why="$why the file has no '# expect: [rule-id]' line;"
    [ "$rc" -eq 1 ] || why="$why exit $rc (expected 1);"
    case "$out" in *"VALID: $f"*) ;; *) why="$why step 1 did not pass;" ;; esac
    case "$out" in *"CHECK FAILED at step 2/3 (semantic)"*) ;; *) why="$why no 'CHECK FAILED at step 2/3 (semantic)';" ;; esac
    case "$out" in *"$rule"*) ;; *) why="$why rule $rule not named;" ;; esac
    if [ -z "$why" ]; then ok "$f: stopped at semantic step (exit 1) with $rule"; else bad "$f:$why"; show "$out"; fi
done

# 4. run.sh reports what the host wrapper passed in.
out=$(COMMIT=abc1234 INTENT_CLEAN=yes sh c4/run.sh check 2>&1); rc=$?
case "$out" in
    *"commit:       abc1234"*"intent clean: yes"*) [ "$rc" -eq 0 ] && ok "run.sh prints COMMIT and INTENT_CLEAN" || bad "run.sh check exit $rc" ;;
    *) bad "run.sh did not print COMMIT/INTENT_CLEAN"; show "$out" ;;
esac
out=$(env -u COMMIT -u INTENT_CLEAN sh c4/run.sh check 2>&1)
case "$out" in
    *"commit:       MISSING"*"intent clean: MISSING"*) ok "run.sh prints MISSING without the wrapper's values" ;;
    *) bad "run.sh did not print MISSING"; show "$out" ;;
esac

# 5. Exit code 2 = could not run: a missing file, an unknown stage, a crashed C1 script.
out=$(sh c4/check.sh c1/tests/no-such-file.yaml 2>&1); rc=$?
[ "$rc" -eq 2 ] && ok "missing intent file: exit 2" || { bad "missing intent file: exit $rc (expected 2)"; show "$out"; }
out=$(sh c4/run.sh no-such-stage 2>&1); rc=$?
[ "$rc" -eq 2 ] && ok "unknown stage: exit 2" || { bad "unknown stage: exit $rc (expected 2)"; show "$out"; }
out=$(sh c4/check.sh c1 2>&1); rc=$?          # a folder, not a file: open() fails inside validate.py
case "$out" in
    *"CHECK ERROR"*) [ "$rc" -eq 2 ] && ok "crash in a C1 script (intent is a folder): exit 2, not 1" \
                         || { bad "crash: exit $rc (expected 2)"; show "$out"; } ;;
    *) [ "$rc" -eq 2 ] && ok "intent is a folder: exit 2 (reported by the C1 script)" \
           || { bad "intent is a folder: exit $rc (expected 2)"; show "$out"; } ;;
esac

# 6. C4's own rule at step 3: implementation nftables is refused (design Q7).
sed 's/^  implementation: openflow$/  implementation: nftables/' c1/intent/teras-hub.yaml > /tmp/c4-nftables.yaml
out=$(sh c4/check.sh /tmp/c4-nftables.yaml 2>&1); rc=$?
why=""
grep -q '^  implementation: nftables$' /tmp/c4-nftables.yaml || why="$why the copy does not say nftables;"
[ "$rc" -eq 1 ] || why="$why exit $rc (expected 1);"
case "$out" in *"SEMANTIC OK"*|*"CHECK 3/3"*) ;; *) why="$why steps 1-2 did not pass;" ;; esac
case "$out" in *"CHECK FAILED at step 3/3 (support)"*"[openflow-only]"*|*"[openflow-only]"*"CHECK FAILED at step 3/3 (support)"*) ;;
    *) why="$why no 'CHECK FAILED at step 3/3 (support)' with [openflow-only];" ;; esac
if [ -z "$why" ]; then ok "implementation nftables: stopped at step 3/3 (support) with [openflow-only] (exit 1)"
else bad "implementation nftables:$why"; fi
show "$out"
rm -f /tmp/c4-nftables.yaml

echo
echo "SUMMARY: PASS $PASS / FAIL $FAIL"
[ "$FAIL" -eq 0 ]

#!/bin/sh
# C1 M4: tests for c1/semantic_check.py (the rules YANG cannot easily express).
#   1. c1/intent/teras-hub.yaml must pass semantic_check.py (exit 0, no rule id printed).
#   2. Each c1/tests/semantic/bad-*.yaml has a line "# expect: [rule-id]". For each one:
#      validate.py must accept it (exit 0: YANG-valid), semantic_check.py must reject it
#      (exit 1), and the output must name the expected rule id and no other rule id.
#   3. c1/tests/semantic/test_ipv6_in_block.py: [ipv6-in-block] on data (no YANG-valid file reaches it).
# One PASS/FAIL line per test with the reason, then the output of semantic_check.py (indented).
# Exits 0 only if every test behaves as expected.
# Writes nothing to the repo (works with the repo mounted read-only). Run it from the repo root:
#   docker run --rm --network none -v "${PWD}:/workspace:ro" -w /workspace teras-hub-runner:1 sh c1/tests/semantic/run_semantic_tests.sh
GOOD=c1/intent/teras-hub.yaml
DIR=c1/tests/semantic
PASS=0
FAIL=0
export PYTHONDONTWRITEBYTECODE=1   # Python must not write __pycache__ into the repo

if [ ! -f c1/semantic_check.py ] || [ ! -f c1/validate.py ]; then
    echo "ERROR: run this from the repo root (c1/semantic_check.py not found)" >&2
    exit 2
fi

ok()   { PASS=$((PASS + 1)); echo "PASS $1: $2"; }
bad()  { FAIL=$((FAIL + 1)); echo "FAIL $1: $2"; }
show() { printf '%s\n' "$1" | sed 's/^/    | /'; }   # print command output, indented
join() { printf '%s' "$1" | tr '\n' ' '; }              # several lines -> one line

# Rule ids in an output: every line that starts with "[rule-id]" (one id per line, sorted, unique).
rule_ids() { printf '%s\n' "$1" | sed -n 's/^\(\[[a-z0-9-]*\]\).*/\1/p' | sort -u; }

echo "== $(python3 --version), yanglint $(yanglint --version | cut -d' ' -f2)"
echo

# 1. The real intent must pass.
out=$(python3 c1/semantic_check.py "$GOOD" 2>&1); rc=$?
ids=$(rule_ids "$out")
case "$out" in
    *Traceback*) bad "$GOOD" "semantic_check.py crashed (Python traceback)" ;;
    *) if [ "$rc" -eq 0 ] && [ -z "$ids" ]; then
           ok "$GOOD" "semantic_check.py exit 0, no rule broken"
       else
           bad "$GOOD" "expected exit 0 and no rule id, got exit $rc and: $(join "$ids")"
       fi ;;
esac
show "$out"

# 2. Each bad file must be YANG-valid and break exactly its own rule.
for f in "$DIR"/bad-*.yaml; do
    if [ ! -f "$f" ]; then bad "$DIR" "no bad-*.yaml files found"; break; fi
    expect=$(sed -n 's/^# expect: *\(\[[a-z0-9-]*\]\) *$/\1/p' "$f" | head -n 1)
    if [ -z "$expect" ]; then
        bad "$f" "no '# expect: [rule-id]' line in the file"
        continue
    fi
    vout=$(python3 c1/validate.py "$f" 2>&1); vrc=$?
    if [ "$vrc" -ne 0 ]; then
        bad "$f" "not YANG-valid (validate.py exit $vrc), so it cannot test $expect"
        show "$vout"
        continue
    fi
    out=$(python3 c1/semantic_check.py "$f" 2>&1); rc=$?
    ids=$(rule_ids "$out")
    others=$(printf '%s\n' "$ids" | grep -vxF -- "$expect")   # rule ids other than the expected one
    case "$out" in
        *Traceback*) bad "$f" "semantic_check.py crashed (Python traceback)" ;;
        *) if [ "$rc" -ne 1 ]; then
               bad "$f" "YANG-valid, but semantic_check.py gave exit $rc (expected 1 with $expect)"
           elif ! printf '%s\n' "$ids" | grep -qxF -- "$expect"; then
               bad "$f" "rejected for the wrong rule: expected $expect, got $(join "${ids:-no rule id}")"
           elif [ -n "$others" ]; then
               bad "$f" "rejected by $expect but also by other rule(s): $(join "$others")"
           else
               ok "$f" "YANG-valid (validate.py exit 0); semantic_check.py exit 1 with $expect only"
           fi ;;
    esac
    show "$out"
done

# 3. Rules no YANG-valid file can reach with libyang 2 (YANG rejects such a file first), tested on data directly.
f=c1/tests/semantic/test_ipv6_in_block.py
out=$(python3 "$f" 2>&1); rc=$?
case "$out" in
    *Traceback*) bad "$f" "crashed (Python traceback)" ;;
    *) if [ "$rc" -eq 0 ]; then ok "$f" "[ipv6-in-block] on data, every case as expected"
       else bad "$f" "[ipv6-in-block] on data: a case did not behave as expected (exit $rc)"; fi ;;
esac
show "$out"

echo
echo "SUMMARY: PASS $PASS / FAIL $FAIL"
[ "$FAIL" -eq 0 ]

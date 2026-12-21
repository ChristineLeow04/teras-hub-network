#!/usr/bin/env bash
# C4 live test of the network API (curveball: leaked API token, ADR-012), against the API running in teras-c4.
# Run from Git Bash on the host (or any bash with Docker), from anywhere in the repo:
#   bash c4/tests/test_api_live.sh
#
# Needs: a running teras-c4 with the API started (bash c4/bootstrap.sh, or bash c4/api.sh start), the API settings
# installed (bash c4/pipeline.sh apply once), c4/.env with both client secrets (see c4/.env.example), and a committed
# c1/intent and c1/yang (it runs bash c4/pipeline.sh approve).
# What it changes: it approves the committed intent (c4/build/approved/), logs in (new tokens in c4/build/api/), and
# moves c4/build/approved/approved.json aside for one request, then puts it back. Its netops APPLY and DRIFT go through
# the normal pipeline stages and change the network only if it differs from the committed intent (it should not).
# Everything it writes is under c4/build/ (gitignored). It writes no evidence.
#
# Checks:
#    1. health: HTTP 200 and the SHA-256 of the installed settings file
#    2. a wrong secret: 401, and the audit log records "wrong secret" with no token ID
#    3. viewer login, GET /plan with its token: 200, stage exit 0; the audit line has its token ID and the commit
#    4. viewer POST /apply: 403
#    5. no token, a malformed token, a forged token (right ID, wrong secret part): 401 each
#    6. netops POST /apply without an approved intent: 409, nothing run
#    7. netops POST /apply with the approved intent: 200, stage exit 0 (nothing to apply)
#    8. netops GET /drift: 200, stage exit 0 (no drift)
#    9. no token issued by this run, and no client secret, is in the audit log or the token store
#   10. no client secret is in the process list of teras-c4 (only variable names go on the docker command line)
# Exit code: 0 if every check passed, 1 if one failed, 2 if it could not start.
set -u
cd "$(dirname "$0")/../.." || exit 2
export MSYS_NO_PATHCONV=1
C=${CONTAINER:-teras-c4}
AUDIT=c4/build/api/audit.log
TOKENS=c4/build/api/tokens.json
MANIFEST=c4/build/approved/approved.json
PASS=0
FAIL=0

ok()  { PASS=$((PASS + 1)); echo "PASS  $1"; }
bad() { FAIL=$((FAIL + 1)); echo "FAIL  $1"; }
has() { printf '%s\n' "$1" | grep -qF -- "$2"; }
show() { printf '%s\n' "$1" | sed 's/^/      | /'; }

if [ "$(docker container inspect -f '{{.State.Running}}' "$C" 2>/dev/null)" != true ]; then
    echo "ERROR: network container $C is not running (bash c4/bootstrap.sh)"; exit 2
fi
if [ ! -f c4/.env ]; then
    echo "ERROR: c4/.env not found (copy c4/.env.example and set both secrets)"; exit 2
fi
if ! bash c4/api.sh status >/dev/null 2>&1; then
    echo "ERROR: the API does not answer (bash c4/api.sh start)"; exit 2
fi
if ! bash c4/pipeline.sh approve >/dev/null; then
    echo "ERROR: bash c4/pipeline.sh approve failed (commit c1/intent and c1/yang first)"; exit 2
fi
COMMIT=$(sed -n 's/.*"commit": "\([0-9a-f]*\)".*/\1/p' "$MANIFEST")
echo "test_api_live: container $C, approved commit $COMMIT"

# 1. health
out=$(bash c4/api.sh status 2>&1)
installed=$(docker exec -w /workspace "$C" sha256sum c4/build/api/settings.json 2>/dev/null | cut -d' ' -f1)
if has "$out" "HTTP 200" && [ -n "$installed" ] && has "$out" "\"settings_sha256\": \"$installed\""; then
    ok "1. health: HTTP 200, serves the installed settings (sha256 ${installed:0:12}...)"
else
    bad "1. health: expected HTTP 200 and settings sha256 $installed"; show "$out"
fi

# 2. a wrong secret (as the client; the real secret is not passed)
before=$(wc -l < "$AUDIT")
out=$(docker exec -w /workspace -e TERAS_API_VIEWER_SECRET=wrong-secret-for-the-test "$C" \
      python3 c4/api_client.py login viewer 2>&1); rc=$?
line=$(tail -n +"$((before + 1))" "$AUDIT" | grep -F '"path": "/api/v1/auth/token"' | tail -n 1)
if [ "$rc" -eq 1 ] && has "$out" "HTTP 401" && has "$line" "wrong secret for client viewer" \
   && has "$line" '"token_id": "-"'; then
    ok "2. wrong secret: 401; audit: wrong secret, no token ID"
else
    bad "2. wrong secret: expected 401 and an audit line"; show "$out"; show "$line"
fi

# 3. viewer login and plan
out=$(bash c4/api.sh login viewer 2>&1); rc=$?
VTOKEN=$(printf '%s\n' "$out" | tail -n 1)
VID=${VTOKEN%%.*}
if [ "$rc" -eq 0 ] && printf '%s' "$VID" | grep -Eq '^[0-9a-f]{12}$'; then
    out=$(bash c4/api.sh token "$VTOKEN" plan 2>&1); rc=$?
    line=$(grep -F "\"token_id\": \"$VID\"" "$AUDIT" | grep -F '"path": "/api/v1/plan"' | tail -n 1)
    if [ "$rc" -eq 0 ] && has "$out" "HTTP 200 GET /api/v1/plan: stage exit 0" && has "$line" "\"commit\": \"$COMMIT\""; then
        ok "3. viewer: login (token ID $VID), GET /plan 200, stage exit 0; audit has the token ID and commit $COMMIT"
    else
        bad "3. viewer plan: expected 200, stage exit 0, audit with $VID"; show "$out"; show "$line"
    fi
else
    bad "3. viewer login failed (exit $rc)"; show "$out"; VTOKEN="none"; VID="none"
fi

# 4. viewer apply
out=$(bash c4/api.sh token "$VTOKEN" apply 2>&1); rc=$?
if [ "$rc" -eq 1 ] && has "$out" "HTTP 403 POST /api/v1/apply: role viewer may not run apply"; then
    ok "4. viewer POST /apply: 403"
else
    bad "4. viewer apply: expected 403 (exit 1), got exit $rc"; show "$out"
fi

# 5. no token, malformed, forged
out=$(docker exec -w /workspace "$C" python3 -c "
import sys; sys.path.insert(0, 'c4'); import api_client as c
print(c.request('GET', '/plan', token=None, timeout=30)[0])" 2>&1)
m=$(bash c4/api.sh token not-a-token plan 2>&1)
f=$(bash c4/api.sh token "$VID.forged-secret-part" plan 2>&1)
if [ "$out" = 401 ] && has "$m" "HTTP 401" && has "$f" "HTTP 401" \
   && grep -F "\"token_id\": \"$VID\"" "$AUDIT" | grep -qF "wrong secret part for this token ID"; then
    ok "5. no token, malformed token, forged token: 401 each (forged one logged with its ID $VID)"
else
    bad "5. expected 401 three times"; show "$out"; show "$m"; show "$f"
fi

# 6. netops apply without an approval
mv "$MANIFEST" "$MANIFEST.away" || exit 2
out=$(bash c4/api.sh run netops apply 2>&1); rc=$?
mv "$MANIFEST.away" "$MANIFEST" || exit 2
if [ "$rc" -eq 1 ] && has "$out" "HTTP 409 POST /api/v1/apply: no approved intent"; then
    ok "6. netops POST /apply without an approved intent: 409, nothing run"
else
    bad "6. expected 409 without approval, got exit $rc"; show "$out"
fi

# 7. netops apply with the approval
out=$(bash c4/api.sh run netops apply 2>&1); rc=$?
if [ "$rc" -eq 0 ] && has "$out" "HTTP 200 POST /api/v1/apply: stage exit 0, approved commit $COMMIT" \
   && has "$out" "APPLY: nothing to apply"; then
    ok "7. netops POST /apply: 200, stage exit 0, nothing to apply (approved commit $COMMIT)"
else
    bad "7. expected 200 and nothing to apply, got exit $rc"; show "$out"
fi

# 8. netops drift
out=$(bash c4/api.sh run netops drift 2>&1); rc=$?
if [ "$rc" -eq 0 ] && has "$out" "HTTP 200 GET /api/v1/drift: stage exit 0" && has "$out" "DRIFT: none."; then
    ok "8. netops GET /drift: 200, no drift"
else
    bad "8. expected no drift, got exit $rc"; show "$out"
fi

# 9 and 10. no token or secret stored or visible
leaks=""
for s in $(sed -n 's/^TERAS_API_[A-Z_]*=//p' c4/.env) "${VTOKEN#*.}"; do
    [ -n "$s" ] || continue
    grep -qF -- "$s" "$AUDIT" "$TOKENS" 2>/dev/null && leaks="$leaks found-in-files"
done
if [ -z "$leaks" ]; then
    ok "9. no client secret and no token secret part in $AUDIT or $TOKENS"
else
    bad "9. a secret or token is stored:$leaks"
fi
ps_out=$(docker exec "$C" ps -o args 2>&1)
leaks=""
for s in $(sed -n 's/^TERAS_API_[A-Z_]*=//p' c4/.env); do
    has "$ps_out" "$s" && leaks="$leaks found-in-ps"
done
if [ -z "$leaks" ] && has "$ps_out" "python3 c4/api.py"; then
    ok "10. the API runs (python3 c4/api.py) and no client secret is in teras-c4's process list"
else
    bad "10. secret in the process list, or the API process not found:$leaks"
fi

echo
echo "SUMMARY: PASS $PASS / FAIL $FAIL"
[ "$FAIL" -eq 0 ]

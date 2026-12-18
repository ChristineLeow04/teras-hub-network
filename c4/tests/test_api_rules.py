#!/usr/bin/env python3
"""C4 unit tests for the network API's rules (curveball: leaked API token, ADR-012). No network, no server.

What is tested, with a fake clock and temporary files only (the repo can be mounted read-only):
    - RENDER's api-settings from the real intent, and from an intent without api;
    - login: right secret, wrong secret, unknown client, disabled client (weak or short secret), no settings;
    - the token store keeps only the SHA-256 of a token's secret part, never the token;
    - authenticate: a valid token; expiry at token-lifetime; a lower token-lifetime in the intent shortens tokens
      already issued; a revoked ID; a removed client; a malformed, unknown or forged token; no bearer header;
    - authorize: viewer may plan/verify/drift but not apply; netops may apply; a role change takes effect at once;
    - the audit record holds the token ID, never the token;
    - the approval check: the approved files pass; a changed, extra or missing file, a tampered copy and no manifest
      are refused;
    - PLAN's compare_api: create, unchanged, update (revoke, lifetime), a broken live file, no api; and APPLY's write
      order puts the API settings after every network command;
    - the stage environment the API gives to c4/run.sh has no client secret.
Run in the pipeline image from the repo root:
    docker run --rm --network none -v "${PWD}:/workspace:ro" -w /workspace teras-hub-runner:1 python3 c4/tests/test_api_rules.py
Exit code: 0 if every case behaved as expected, 1 otherwise.
"""
import hashlib
import json
import os
import shutil
import sys
import tempfile

sys.dont_write_bytecode = True
REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(REPO, "c4"))
sys.path.insert(0, os.path.join(REPO, "c1"))
sys.path.insert(0, os.path.join(REPO, "c4", "tests"))

import api as SERVER                # noqa: E402
import api_auth as A                # noqa: E402
import constants as K               # noqa: E402
import plan as P                    # noqa: E402
import render                       # noqa: E402
from plan_fixture import INTENT, run   # noqa: E402

RESULTS = {"PASS": 0, "FAIL": 0}
TMP = tempfile.mkdtemp(prefix="test_api_rules.")
NOW = 1_800_000_000                 # a fixed Unix time (2027-01-15T08:00:00Z)
ENV = {"TERAS_API_VIEWER_SECRET": "viewer-secret-for-tests-only-1", "TERAS_API_NETOPS_SECRET": "netops-secret-for-tests-only-1"}


def report(ok, name, detail):
    key = "PASS" if ok else "FAIL"
    RESULTS[key] += 1
    print(f"{key} {name}: {detail}")


def refused(fn):
    """Run fn; return the Refused it raises, or None."""
    try:
        fn()
    except A.Refused as r:
        return r
    return None


def store(name):
    return A.TokenStore(os.path.join(TMP, name))


SETTINGS = render.render_api_settings(INTENT)

# 1. RENDER
report(SETTINGS == {"token-lifetime": 900, "revoked-token": [],
                    "client": [{"name": "netops", "role": "netops", "secret-env": "TERAS_API_NETOPS_SECRET"},
                               {"name": "viewer", "role": "viewer", "secret-env": "TERAS_API_VIEWER_SECRET"}]},
       "render: the real intent", json.dumps(SETTINGS, sort_keys=True))
no_api = {k: v for k, v in INTENT.items() if k != "api"}
got = render.render_api_settings(no_api)
report(got == A.EMPTY_SETTINGS, "render: an intent without api = no client", json.dumps(got, sort_keys=True))

# 2. login
s = store("tokens-login.json")
issued = A.login(SETTINGS, ENV, "netops", ENV["TERAS_API_NETOPS_SECRET"], NOW, s)
tid, _, part = issued["token"].partition(".")
report(len(tid) == 12 and all(c in "0123456789abcdef" for c in tid) and tid == issued["token_id"] and len(part) >= 40
       and issued["role"] == "netops" and issued["expires_in"] == 900,
       "login: right secret = a token <12 hex ID>.<secret part>, role netops, 900 s",
       f"token ID {tid}, secret part {len(part)} characters, expires {issued['expires_at']}")
text = open(s.path).read()
rec = json.loads(text)[tid]
report(part not in text and issued["token"] not in text and rec["sha256"] == hashlib.sha256(part.encode()).hexdigest()
       and rec["expires"] == NOW + 900,
       "store: only the SHA-256 of the secret part, never the token", f"record {json.dumps(rec, sort_keys=True)}")
r1 = refused(lambda: A.login(SETTINGS, ENV, "netops", "wrong-secret-wrong-secret", NOW, s))
r2 = refused(lambda: A.login(SETTINGS, ENV, "admin", ENV["TERAS_API_NETOPS_SECRET"], NOW, s))
report(r1 and r2 and r1.status == r2.status == 401 and r1.public == r2.public and "wrong secret" in r1.detail
       and "no client" in r2.detail,
       "login: wrong secret and unknown client = the same 401 answer, different audit detail",
       f"{r1 and r1.public!r}; audit: {r1 and r1.detail!r} / {r2 and r2.detail!r}")
for label, value in (("change-me", "change-me"), ("15 characters", "x" * 15), ("unset", None)):
    env = dict(ENV)
    if value is None:
        env.pop("TERAS_API_VIEWER_SECRET")
    else:
        env["TERAS_API_VIEWER_SECRET"] = value
    r = refused(lambda: A.login(SETTINGS, env, "viewer", value or "", NOW, s))
    report(r is not None and r.status == 401 and "disabled" in r.detail,
           f"login: secret {label} = client disabled (401)", r.detail if r else "not refused")
r = refused(lambda: A.login(A.EMPTY_SETTINGS, ENV, "netops", ENV["TERAS_API_NETOPS_SECRET"], NOW, s))
report(r is not None and r.status == 401, "login: no settings installed = no login (401)", r.detail if r else "accepted")
report(A.enabled_clients(SETTINGS, ENV) == ["netops", "viewer"] and A.enabled_clients(SETTINGS, {}) == [],
       "enabled clients", f"with secrets: {A.enabled_clients(SETTINGS, ENV)}, without: {A.enabled_clients(SETTINGS, {})}")

# 3. authenticate
bearer = "Bearer " + issued["token"]
who = A.authenticate(SETTINGS, bearer, NOW + 899, s)
report(who == {"token_id": tid, "client": "netops", "role": "netops"}, "authenticate: valid 899 s after login",
       json.dumps(who, sort_keys=True))
r = refused(lambda: A.authenticate(SETTINGS, bearer, NOW + 900, s))
report(r is not None and r.status == 401 and r.public == "token expired" and r.token_id == tid,
       "authenticate: expired at exactly token-lifetime (900 s)", r.detail if r else "accepted")
r = refused(lambda: A.authenticate(SETTINGS, bearer, NOW + 3 * 86400, s))
report(r is not None and r.public == "token expired",
       "authenticate: the incident's window (3 days later) = expired", r.detail if r else "accepted")
shorter = dict(SETTINGS, **{"token-lifetime": 60})
r = refused(lambda: A.authenticate(shorter, bearer, NOW + 100, s))
report(r is not None and r.public == "token expired",
       "authenticate: token-lifetime lowered to 60 s in the intent cuts a token issued 100 s ago",
       r.detail if r else "accepted")
revoked = dict(SETTINGS, **{"revoked-token": [tid]})
r = refused(lambda: A.authenticate(revoked, bearer, NOW + 10, s))
report(r is not None and r.status == 401 and r.public == "token revoked" and r.token_id == tid,
       "authenticate: ID in api/revoked-token = refused", r.detail if r else "accepted")
removed = dict(SETTINGS, client=[c for c in SETTINGS["client"] if c["name"] != "netops"])
r = refused(lambda: A.authenticate(removed, bearer, NOW + 10, s))
report(r is not None and "no longer in the intent" in r.detail, "authenticate: client removed from the intent = refused",
       r.detail if r else "accepted")
cases = (("no header", None, "no bearer token"), ("not Bearer", "Basic abc", "no bearer token"),
         ("malformed", "Bearer not-a-token", "malformed token"),
         ("unknown ID", "Bearer 0123456789ab." + part, "unknown token ID"),
         ("forged secret part", f"Bearer {tid}.{part[:-1]}X", "wrong secret part"))
for label, header, want in cases:
    r = refused(lambda: A.authenticate(SETTINGS, header, NOW + 10, s))
    report(r is not None and r.status == 401 and want in r.detail, f"authenticate: {label} = 401",
           r.detail if r else "accepted")

# 4. authorize
v_issued = A.login(SETTINGS, ENV, "viewer", ENV["TERAS_API_VIEWER_SECRET"], NOW, s)
viewer = A.authenticate(SETTINGS, "Bearer " + v_issued["token"], NOW + 1, s)
ok_viewer = all(refused(lambda st=st: A.authorize(viewer, st)) is None for st in ("plan", "verify", "drift"))
r = refused(lambda: A.authorize(viewer, "apply"))
report(ok_viewer and r is not None and r.status == 403, "authorize: viewer may plan/verify/drift, not apply (403)",
       r.detail if r else "apply allowed")
report(refused(lambda: A.authorize(who, "apply")) is None, "authorize: netops may apply", "allowed")
demoted = dict(SETTINGS, client=[dict(c, role="viewer") for c in SETTINGS["client"]])
who2 = A.authenticate(demoted, bearer, NOW + 10, s)
r = refused(lambda: A.authorize(who2, "apply"))
report(who2["role"] == "viewer" and r is not None and r.status == 403,
       "authorize: netops moved to viewer in the intent loses apply at once", r.detail if r else "allowed")

# 5. audit record
line = json.dumps(A.audit_record(NOW, "POST", "/api/v1/apply", 200, token_id=tid, client="netops", role="netops",
                                 detail="apply ran, exit 0", stage_exit=0, commit="abc1234"), sort_keys=True)
report(tid in line and part not in line and issued["token"] not in line and '"time": "2027-01-15T08:00:00Z"' in line,
       "audit: token ID and time, never the token", line)

# 6. approval
repo = os.path.join(TMP, "repo")
files = {"c1/intent/teras-hub.yaml": b"api: {}\n", "c1/yang/teras-hub-intent.yang": b"module x {}\n"}
manifest = {"commit": "abc1234", "approved_at": "x", "files": {}}
for path, data in files.items():
    for base in (repo, os.path.join(repo, K.API_APPROVED_DIR, "abc1234")):
        os.makedirs(os.path.dirname(os.path.join(base, path)), exist_ok=True)
        with open(os.path.join(base, path), "wb") as f:
            f.write(data)
    manifest["files"][path] = hashlib.sha256(data).hexdigest()
mpath = os.path.join(repo, K.API_APPROVED_MANIFEST)
with open(mpath, "w") as f:
    json.dump(manifest, f)
report(A.check_approval(repo) == ("abc1234", None), "approval: files on disk = approved files", "commit abc1234")
intent_path = os.path.join(repo, "c1/intent/teras-hub.yaml")
with open(intent_path, "wb") as f:
    f.write(b"api: {token-lifetime: 259200}\n")
c, why = A.check_approval(repo)
report(c is None and "has changed since it was approved" in why, "approval: intent edited after approve = refused", why)
with open(intent_path, "wb") as f:
    f.write(files["c1/intent/teras-hub.yaml"])
extra = os.path.join(repo, "c1/intent/extra.yaml")
open(extra, "w").close()
c, why = A.check_approval(repo)
report(c is None and "extra: ['c1/intent/extra.yaml']" in why, "approval: an extra file = refused", why)
os.remove(extra)
copy_path = os.path.join(repo, K.API_APPROVED_DIR, "abc1234", "c1/yang/teras-hub-intent.yang")
with open(copy_path, "wb") as f:
    f.write(b"tampered\n")
c, why = A.check_approval(repo)
report(c is None and "approved copy" in why, "approval: a tampered approved copy = refused", why)
os.remove(mpath)
c, why = A.check_approval(repo)
report(c is None and "pipeline.sh approve" in why, "approval: no manifest = refused", why)

# 7. PLAN's compare_api and APPLY's write order
def api_plan(want, live_raw):
    plan = P.Plan()
    P.compare_api(plan, want, live_raw)
    return plan


live_same = (json.dumps(SETTINGS, indent=2, sort_keys=True) + "\n").encode()
p = api_plan(SETTINGS, None)
a = p.actions[0] if p.actions else {}
report(len(p.actions) == 1 and a["op"] == "create" and a["kind"] == "api-settings"
       and a["commands"] == [["install", "-D", "-m", "0644", "c4/build/api-settings.json", K.API_SETTINGS_LIVE]]
       and a["step"] == K.APPLY_STEPS["api-settings"],
       "compare_api: no live file = create, one install command", P.action_line(a) if a else "no action")
p = api_plan(SETTINGS, live_same)
report(not p.actions and p.unchanged == 1, "compare_api: same settings = unchanged", f"{p.unchanged} unchanged")
p = api_plan(SETTINGS, json.dumps(SETTINGS).encode())
report(not p.actions, "compare_api: other whitespace only = unchanged", f"{len(p.actions)} action(s)")
leak = "a1b2c3d4e5f6"
p = api_plan(dict(SETTINGS, **{"revoked-token": [leak]}), live_same)
report(len(p.actions) == 1 and p.actions[0]["op"] == "update" and f"revoke {leak}" in p.actions[0]["detail"],
       "compare_api: a revoked ID added to the intent = update", P.action_line(p.actions[0]) if p.actions else "none")
hand = (json.dumps(dict(SETTINGS, **{"token-lifetime": 259200})) + "\n").encode()
p = api_plan(SETTINGS, hand)
report(len(p.actions) == 1 and "token-lifetime 259200 -> 900" in p.actions[0]["detail"],
       "compare_api: live file edited by hand (lifetime 3 days) = update back to the intent",
       P.action_line(p.actions[0]) if p.actions else "none")
p = api_plan(SETTINGS, b"{not json")
report(len(p.actions) == 1 and "not valid JSON" in p.actions[0]["detail"], "compare_api: broken live file = update",
       P.action_line(p.actions[0]) if p.actions else "none")
p = api_plan(A.EMPTY_SETTINGS, None)
report(not p.actions, "compare_api: no api in the intent and no live file = nothing to do", f"{p.unchanged} unchanged")


def change_metric(live):
    for r in live["routes"]["vtep-a"]:
        if r["metric"] == 100:
            r["metric"] = 150


plan = run(change_metric)
P.compare_api(plan, SETTINGS, None)
w = P.writes(plan)
report(len(w) >= 2 and w[-1]["argv"][0] == "install" and all(x["argv"][0] != "install" for x in w[:-1]),
       "write order: the API settings after every network command", " | ".join(x["action"] for x in w))

# 8. the stage environment
os.environ.update(ENV)
env = SERVER.stage_environment(SETTINGS, "abc1234")
report(not any(k in env for k in ENV) and env["COMMIT"] == "abc1234" and env["INTENT_CLEAN"] == "yes"
       and env["INTENT"] == K.DEFAULT_INTENT,
       "stage environment: no client secret; COMMIT and INTENT_CLEAN from the approval",
       f"COMMIT={env['COMMIT']} INTENT_CLEAN={env['INTENT_CLEAN']}")
env = SERVER.stage_environment(SETTINGS, None)
report(env["COMMIT"] == "MISSING" and env["INTENT_CLEAN"] == "no", "stage environment: no approval = INTENT_CLEAN no",
       f"COMMIT={env['COMMIT']} INTENT_CLEAN={env['INTENT_CLEAN']}")

shutil.rmtree(TMP)
print()
print(f"SUMMARY: PASS {RESULTS['PASS']} / FAIL {RESULTS['FAIL']}")
sys.exit(0 if RESULTS["FAIL"] == 0 else 1)

#!/usr/bin/env python3
"""C4 M4 unit tests for APPLY (c4/apply.py), with a FAKE runner: no network, no command is really run.

The plans come from PLAN's compare() on the in-memory network of plan_fixture.py (the real intent, one change each).
What is tested: the committed-intent guard; that APPLY runs exactly plan.json's "writes" in order and then the C3 call
once; stop at the first failure with the applied / failed / not applied lists (DaoPhang's M4 answer 5: fake runner
only, a live failure test is still missing, DESIGN 6.5); the policy check before C3's script; --reviewed's comparison;
and that APPLY derives nothing (it runs the record it is given, even an edited one). Writes nothing.
Run in the pipeline image from the repo root:
    docker run --rm --network none -v "${PWD}:/workspace:ro" -w /workspace teras-hub-runner:1 python3 c4/tests/test_apply_rules.py
Exit code: 0 if every case behaved as expected, 1 otherwise.
"""
import copy
import json
import os
import sys

sys.dont_write_bytecode = True
REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(REPO, "c4"))
sys.path.insert(0, os.path.join(REPO, "c1"))
sys.path.insert(0, os.path.join(REPO, "c4", "tests"))

import apply as A                   # noqa: E402
import plan as P                    # noqa: E402
from plan_fixture import INTENT, run   # noqa: E402

RESULTS = {"PASS": 0, "FAIL": 0}


def report(ok, name, detail):
    key = "PASS" if ok else "FAIL"
    RESULTS[key] += 1
    print(f"{key} {name}: {detail}")


def record_of(plan):
    """What plan.json would hold for this plan (the keys APPLY reads)."""
    return {"actions": plan.changes(), "unexpected": plan.unexpected(), "writes": P.writes(plan),
            "c3_call": plan.c3_call, "calls_c3_apply": plan.c3_call is not None, "unchanged": plan.unchanged,
            "build_sha256": {"policy.env": "aaa"}, "commit": "abc1234", "intent": "c1/intent/teras-hub.yaml",
            "intent_clean": "yes"}


class Fake:
    """A fake runner: records every (argv, env) and fails at call number fail_at (1-based) with exit 2."""
    def __init__(self, fail_at=None):
        self.calls = []
        self.fail_at = fail_at

    def __call__(self, argv, env):
        self.calls.append((list(argv), env))
        if len(self.calls) == self.fail_at:
            return 2, "", "RTNETLINK answers: File exists\n"
        return 0, "", ""


def run_execute(record, fail_at=None, values_check=lambda build: None):
    fake, lines = Fake(fail_at), []
    ok = A.execute(record, "c4/build", run=fake, out=lines.append, values_check=values_check)
    return ok, fake, lines


GOOD = {"COMMIT": "abc1234", "INTENT_CLEAN": "yes", "INTENT": "c1/intent/teras-hub.yaml"}

# 1. The committed-intent guard (design 2): each missing condition is one reason; all are printed.
report(A.guard(GOOD) == [], "guard: committed default intent passes", "no reason")
for name, env, text in (("no COMMIT", dict(GOOD, COMMIT=""), "COMMIT is missing"),
                        ("COMMIT MISSING", dict(GOOD, COMMIT="MISSING"), "COMMIT is missing"),
                        ("INTENT_CLEAN no", dict(GOOD, INTENT_CLEAN="no"), "INTENT_CLEAN is no"),
                        ("no INTENT_CLEAN", {k: v for k, v in GOOD.items() if k != "INTENT_CLEAN"},
                         "INTENT_CLEAN is missing"),
                        ("a test intent", dict(GOOD, INTENT="c1/tests/bad-fail-mode-standalone.yaml"),
                         "INTENT is c1/tests/bad-fail-mode-standalone.yaml")):
    r = A.guard(env)
    report(len(r) == 1 and text in r[0], f"guard: {name} refused", " || ".join(r))
r = A.guard({"INTENT": "x.yaml"})
report(len(r) == 3, "guard: every reason at once", f"{len(r)} reasons")

# 2. APPLY runs exactly the record's writes, in order, then C3's script once (DaoPhang's M4 answer 1).
d = copy.deepcopy(INTENT)
d["underlay"]["path"][1]["metric"] = 250
rec = record_of(run(data=d))
ok, fake, lines = run_execute(rec)
want = [w["argv"] for w in rec["writes"]]
report(ok and [c[0] for c in fake.calls] == want and all(c[1] is None for c in fake.calls),
       "execute: r2 metric 250 = the 4 commands of plan.json in order, no C3 call",
       " | ".join(P.command_text(c[0]) for c in fake.calls))


def standalone(live): live["ovs"]["vtep-b"]["fail_mode"] = "standalone"


rec = record_of(run(standalone))
ok, fake, lines = run_execute(rec)
report(ok and fake.calls == [(["sh", "c3/way2-openflow/apply.sh"],
                             {"STATEFUL": "1", "POLICY_ENV": "/workspace/c4/build/policy.env"})],
       "execute: C3-area change = only C3's script, once, with STATEFUL from apply.env",
       " | ".join(P.command_text(*c) for c in fake.calls))


def mixed(live):
    live["routes"]["r1"] = [r for r in live["routes"]["r1"] if r["dst"] != "10.62.255.1/32"]
    live["sysctls"][("r2", "net.ipv4.ip_forward")] = "0"
    live["addresses"]["research-a"] = [(x, a) for x, a in live["addresses"]["research-a"]
                                       if (x, a) != ("rs-a0", "10.62.10.11/24")]   # M10a: the IPv4 address only
    live["ovs"]["vtep-a"]["fail_mode"] = "standalone"


rec = record_of(run(mixed))
ok, fake, lines = run_execute(rec)
texts = [P.command_text(c[0], c[1]) for c in fake.calls]
report(ok and texts == ["ip netns exec r2 sysctl -qw net.ipv4.ip_forward=1",
                        "ip -n research-a addr replace 10.62.10.11/24 dev rs-a0",
                        "ip -n r1 route replace 10.62.255.1/32 via 10.62.0.1",
                        "STATEFUL=1 POLICY_ENV=/workspace/c4/build/policy.env sh c3/way2-openflow/apply.sh"],
       "execute: C2 commands in write order, C3's script last", " | ".join(texts))

edited = copy.deepcopy(rec)
edited["writes"] = [{"action": "edited", "argv": ["true"]}]
edited["c3_call"] = None
ok, fake, lines = run_execute(edited)
report(ok and fake.calls == [(["true"], None)], "execute: derives nothing (runs the record it is given)",
       " | ".join(P.command_text(*c) for c in fake.calls))

# 3. Stop at the first failure (design Q21), with the applied / failed / not applied lists; no rollback.
ok, fake, lines = run_execute(rec, fail_at=2)
text = "\n".join(lines)
report(not ok and len(fake.calls) == 2
       and "APPLY FAILED (exit 1) at command 2 of 4: + create address research-a/rs-a0  10.62.10.11/24" in text
       and "  command: ip -n research-a addr replace 10.62.10.11/24 dev rs-a0" in text
       and "  exit: 2" in text and "  stderr: RTNETLINK answers: File exists" in text
       and "Applied (1):\n  ip netns exec r2 sysctl -qw net.ipv4.ip_forward=1" in text
       and "Not applied (2):\n  ip -n r1 route replace 10.62.255.1/32 via 10.62.0.1\n"
           "  STATEFUL=1 POLICY_ENV=/workspace/c4/build/policy.env sh c3/way2-openflow/apply.sh" in text
       and "No rollback" in text,
       "failure at command 2: stops; 1 applied, the failed one, 2 not applied (incl. C3's script)",
       f"{len(fake.calls)} commands run")
print("    | " + "\n    | ".join(lines[lines.index(""):]))

ok, fake, lines = run_execute(rec, fail_at=1)
text = "\n".join(lines)
report(not ok and len(fake.calls) == 1 and "Applied (0):" in text and "Not applied (3):" in text,
       "failure at the first command: nothing else runs", f"{len(fake.calls)} command run")

ok, fake, lines = run_execute(rec, fail_at=4)
text = "\n".join(lines)
report(not ok and "at command 4 of 4: C3 area: one call of C3's script" in text and "Applied (3):" in text
       and "Not applied (0):" in text, "failure of C3's script: the 3 C2 commands stay applied",
       f"{len(fake.calls)} commands run")

# 4. Before C3's script: the policy values check (design 6.3, N3, C3_POLICY_ENV_SUPPORTED False).
ok, fake, lines = run_execute(rec, values_check=lambda build: "c3/policy.env differs in IOT_ALLOWED_TCP_PORTS")
text = "\n".join(lines)
report(not ok and len(fake.calls) == 3 and "  not run: c3/policy.env differs in IOT_ALLOWED_TCP_PORTS" in text,
       "policy values differ just before C3's script: C3's script not run, exit 1", f"{len(fake.calls)} commands run")

# 5. --reviewed: the new plan must equal the saved plan.json.
saved = json.loads(json.dumps(record_of(run(standalone))))      # as read back from plan.json
same = json.loads(json.dumps(record_of(run(standalone))))
report(A.reviewed_differences(saved, same) == [], "reviewed: the same plan", "no difference")
other = json.loads(json.dumps(record_of(run(mixed))))
diffs = A.reviewed_differences(saved, other)
report(any(x.startswith("actions:") for x in diffs) and any("new only:   + create address research-a/rs-a0" in x
                                                            for x in diffs),
       "reviewed: another plan = refused, the different actions listed", " || ".join(diffs[:4]) + " ...")
sha = dict(same, build_sha256={"policy.env": "bbb"})
diffs = A.reviewed_differences(saved, sha)
report(diffs == ["build_sha256.policy.env: saved \"aaa\", new \"bbb\""], "reviewed: a build file changed = refused",
       " || ".join(diffs))
commit = dict(same, commit="def5678")
diffs = A.reviewed_differences(saved, commit)
report(diffs == ["commit: saved \"abc1234\", new \"def5678\""], "reviewed: another commit = refused", " || ".join(diffs))

print()
print(f"SUMMARY: PASS {RESULTS['PASS']} / FAIL {RESULTS['FAIL']}")
sys.exit(0 if RESULTS["FAIL"] == 0 else 1)

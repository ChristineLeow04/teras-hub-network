#!/usr/bin/env python3
"""C4 M6 unit tests for DRIFT (c4/drift.py): no network, PLAN's live read replaced by a FAKE make_plan.

The plans come from PLAN's compare() on the in-memory network of plan_fixture.py (the real intent, one change each).
What is tested: the committed-intent guard in DRIFT's words (and APPLY's words unchanged); DRIFT's exit codes as
designed (0 no drift, 3 drift or unexpected objects, 1 refused, 2 could not run, design N6); the report text; that the
comparison is asked for with the header "DRIFT" and its counts line says "Drift:" (PLAN's still says "Plan:"); and
that DRIFT writes no plan.json and leaves a saved one as it is.
Writes only in a temporary folder. Run in the pipeline image from the repo root:
    docker run --rm --network none -v "${PWD}:/workspace:ro" -w /workspace teras-hub-runner:1 python3 c4/tests/test_drift_rules.py
Exit code: 0 if every case behaved as expected, 1 otherwise.
"""
import contextlib
import io
import os
import sys
import tempfile

sys.dont_write_bytecode = True
REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(REPO, "c4"))
sys.path.insert(0, os.path.join(REPO, "c1"))
sys.path.insert(0, os.path.join(REPO, "c4", "tests"))

import apply as A                   # noqa: E402
import drift as D                   # noqa: E402
import plan as P                    # noqa: E402
from plan_fixture import run        # noqa: E402

RESULTS = {"PASS": 0, "FAIL": 0}
CLEAN = {"COMMIT": "abc1234", "INTENT_CLEAN": "yes", "INTENT": "c1/intent/teras-hub.yaml"}


def report(ok, name, detail):
    key = "PASS" if ok else "FAIL"
    RESULTS[key] += 1
    print(f"{key} {name}: {detail}")


def record_of(plan):
    return {"actions": plan.changes(), "unexpected": plan.unexpected(), "unchanged": plan.unchanged}


class FakeMakePlan:
    """Stands in for plan.make_plan: records each call, prints the plan like PLAN does, returns the given result."""
    def __init__(self, rc, plan):
        self.rc, self.plan, self.calls = rc, plan, []

    def __call__(self, build, show=False, label="PLAN"):
        self.calls.append({"build": build, "label": label})
        if self.plan is not None:
            P.print_plan(self.plan, "c1/intent/teras-hub.yaml", "abc1234", build, label)
        if self.rc is not None:
            return self.rc, self.plan, None
        return None, self.plan, record_of(self.plan)


def run_drift(rc, plan, env=CLEAN, build=None):
    """drift_main with a fake make_plan and the given environment; returns (exit, output, fake)."""
    fake = FakeMakePlan(rc, plan)
    real, saved_env = P.make_plan, dict(os.environ)
    P.make_plan = fake
    os.environ.clear()
    os.environ.update({k: v for k, v in saved_env.items() if k not in CLEAN})
    os.environ.update(env)
    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf):
            code = D.drift_main([build] if build else ["c4/build"])
    finally:
        P.make_plan = real
        os.environ.clear()
        os.environ.update(saved_env)
    return code, buf.getvalue(), fake


# ---- 1. The guard, in DRIFT's words; APPLY's words unchanged ----------------------------------------------------
cases = [
    ("INTENT_CLEAN=no", dict(CLEAN, INTENT_CLEAN="no"),
     "INTENT_CLEAN is no, not yes: commit c1/intent and c1/yang first (DRIFT runs only from the committed intent)"),
    ("no COMMIT", {"INTENT_CLEAN": "yes", "INTENT": CLEAN["INTENT"]},
     "COMMIT is missing: start DRIFT with bash c4/pipeline.sh drift"),
    ("a test INTENT", dict(CLEAN, INTENT="c1/tests/bad-fail-mode-standalone.yaml"),
     "INTENT is c1/tests/bad-fail-mode-standalone.yaml: DRIFT runs only from c1/intent/teras-hub.yaml"),
]
for name, env, want in cases:
    got = A.guard(env, "DRIFT")
    report(got == [want], f"guard (DRIFT): {name}", "; ".join(got))
got = A.guard({"INTENT_CLEAN": "no", "INTENT": "x.yaml"}, "DRIFT")
report(len(got) == 3, "guard (DRIFT): all three at once, every reason given", f"{len(got)} reason(s)")
report(A.guard(CLEAN, "DRIFT") == [], "guard (DRIFT): committed default intent", "no reason")
got = A.guard(dict(CLEAN, INTENT_CLEAN="no"))
report(got == ["INTENT_CLEAN is no, not yes: commit c1/intent and c1/yang first (APPLY runs only from the committed "
               "intent)"], "guard (APPLY, default): text unchanged", "; ".join(got))

for name, env, _want in cases:
    code, out, fake = run_drift(None, run(), env)
    report(code == 1 and "DRIFT REFUSED (exit 1): committed-intent guard" in out and not fake.calls,
           f"drift_main: {name} refused before comparing (exit 1)", f"exit {code}, comparisons {len(fake.calls)}")

# ---- 2. Exit codes and report ---------------------------------------------------------------------------------
code, out, fake = run_drift(None, run())
report(code == 0 and "DRIFT: none. The live network matches the committed intent" in out,
       "no drift: exit 0, 'DRIFT: none'", out.strip().splitlines()[-1])
report(fake.calls == [{"build": "c4/build", "label": "DRIFT"}] and "DRIFT  intent c1/intent/teras-hub.yaml @ abc1234"
       in out, "the comparison is printed under the header DRIFT", f"label {fake.calls[0]['label'] if fake.calls else '-'}")
counts = [line for line in out.splitlines() if " to create, " in line]
report(counts == ["Drift: 0 to create, 0 to update, 0 to delete, 0 unexpected."],
       "the counts line says 'Drift:' (not 'Plan:')", "; ".join(counts))
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    P.print_plan(run(), "c1/intent/teras-hub.yaml", "abc1234", "c4/build")
counts = [line for line in buf.getvalue().splitlines() if " to create, " in line]
report(counts == ["Plan: 0 to create, 0 to update, 0 to delete, 0 unexpected."],
       "PLAN's own counts line still says 'Plan:'", "; ".join(counts))


def standalone(live): live["ovs"]["vtep-b"]["fail_mode"] = "standalone"


def metric50(live):
    live["routes"]["vtep-a"].append({"dst": "10.62.255.2/32", "gateway": "10.62.0.10", "metric": 50,
                                     "protocol": "boot"})


def rogue_ns(live): live["namespaces"].append("rogue")


code, out, _ = run_drift(None, run(standalone))
report(code == 3 and "DRIFT FOUND (exit 3): 1 difference(s) from the committed intent, 0 unexpected object(s)" in out
       and "To restore the committed intent: bash c4/pipeline.sh apply" in out
       and "~ update      ovs-bridge vtep-b/ovs-iot  fail-mode standalone -> secure   [C3 area]" in out,
       "fail mode standalone (fixture: fail mode only, flows unchanged): exit 3, the line, the fix named", [l for l in out.splitlines() if "DRIFT FOUND" in l][0]
       if "DRIFT FOUND" in out else out.strip().splitlines()[-1])
code, out, _ = run_drift(None, run(metric50))
report(code == 3 and "- delete      route vtep-a 10.62.255.2/32 via 10.62.0.10 metric 50" in out
       and "$ ip -n vtep-a route del 10.62.255.2/32 via 10.62.0.10 metric 50" in out,
       "extra route: exit 3, shown with the command apply would run", f"exit {code}")
code, out, _ = run_drift(None, run(rogue_ns))
report(code == 3 and "0 difference(s) from the committed intent, 1 unexpected object(s)" in out
       and "! unexpected  namespace rogue  (not managed; not deleted)" in out
       and "never deleted by the pipeline (design P1)" in out and "To restore" not in out,
       "only an unexpected object: exit 3, P1 note, no apply suggested", f"exit {code}")
code, out, _ = run_drift(1, run())
report(code == 1 and "DRIFT REFUSED (exit 1): the comparison was refused" in out, "PLAN refused: exit 1", f"exit {code}")
code, out, _ = run_drift(2, None)
report(code == 2 and "DRIFT ERROR: the comparison could not run (exit 2, could not run)." in out,
       "PLAN could not run: exit 2", f"exit {code}")
err = io.StringIO()
with contextlib.redirect_stderr(err):
    code = D.drift_main(["a", "b"])
report(code == 2 and "usage:" in err.getvalue(), "two arguments: usage, exit 2", f"exit {code}")

# ---- 3. No plan.json written; a saved one is left as it is ------------------------------------------------------
with tempfile.TemporaryDirectory() as tmp:
    code, _out, _ = run_drift(None, run(standalone), build=tmp)
    report(code == 3 and not os.path.exists(os.path.join(tmp, "plan.json")),
           "drift found: no plan.json written", f"files: {sorted(os.listdir(tmp))}")
    saved = b'{"saved": "for apply --reviewed"}\n'
    with open(os.path.join(tmp, "plan.json"), "wb") as f:
        f.write(saved)
    run_drift(None, run(metric50), build=tmp)
    run_drift(None, run(), build=tmp)
    with open(os.path.join(tmp, "plan.json"), "rb") as f:
        after = f.read()
    report(after == saved, "a saved plan.json is left byte for byte as it was", f"{len(after)} bytes")

print()
print(f"SUMMARY: PASS {RESULTS['PASS']} / FAIL {RESULTS['FAIL']}")
sys.exit(0 if RESULTS["FAIL"] == 0 else 1)

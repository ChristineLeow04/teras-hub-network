#!/usr/bin/env python3
"""C4 stage 4, APPLY: carry out the plan on the live network. The ONLY stage that writes to the network.

Usage (inside the network container teras-c4, from the repo root; c4/run.sh apply runs the guard, CHECK and RENDER
first, all under the pipeline lock):
    python3 c4/apply.py [--reviewed] [BUILD_DIR]
        --reviewed   apply only if the new plan equals the saved BUILD_DIR/plan.json from an earlier "plan"
        BUILD_DIR    folder RENDER wrote (default c4/build)
    python3 c4/apply.py --guard-only     only the committed-intent guard (c4/run.sh runs it before CHECK)

What it does (c4/DESIGN.md section 6; DaoPhang's M4 answers):
    1. Committed-intent guard (design 2, ADR-004): refuses (exit 1, nothing written) unless COMMIT is set,
       INTENT_CLEAN is "yes" and INTENT is the default intent. c4/pipeline.sh sets all three.
    2. Takes the pipeline lock (c4/lock.py) unless c4/run.sh already holds it for the whole stage.
    3. Plans again from c4/build/ and the live network (plan.make_plan, read-only). Refused: exit 1, nothing written.
       --reviewed: the new plan must equal the saved plan.json (actions, their commands, the C3 call, the build
       files' sha256, the commit): else exit 1, "network or intent changed since PLAN, run plan again".
    4. Empty plan: "nothing to apply", no write command.
    5. Runs plan.json's "writes" in order (the exact argv lists PLAN made; APPLY derives nothing), then "c3_call"
       (C3's script) once if PLAN set it. Before that call, while C3_POLICY_ENV_SUPPORTED is False, it checks again
       that the rendered policy.env values equal c3/policy.env's (design 6.3, N3).
    6. Stops at the first command that fails: prints what was applied, what failed (command, exit, stderr) and what
       was not applied. No rollback (design Q21): fix the cause and run apply again; it plans from the live state.
    7. Deletes plan.json (a reviewed plan is applied once), writes the whole output to BUILD_DIR/apply.log, and
       ends with "next: bash c4/pipeline.sh verify".

Exit codes (c4/run.sh): 0 = applied, or nothing to apply; 3 = applied, but unexpected objects remain (they are never
touched; VERIFY fails on them, design N7); 1 = refused or a command failed; 2 = could not run.
"""
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)

import constants as K                  # noqa: E402
import lock as LK                      # noqa: E402
import plan as P                       # noqa: E402

NO_ROLLBACK = ("No rollback (design Q21). Fix the cause and run apply again: it plans from the live state, "
               "so it carries on from here.")


def guard(env, stage="APPLY"):
    """The committed-intent guard: every reason STAGE (APPLY, or DRIFT) must refuse (empty list = may run)."""
    reasons = []
    commit = env.get("COMMIT", "")
    if commit in ("", "MISSING"):
        reasons.append(f"COMMIT is missing: start {stage} with bash c4/pipeline.sh {stage.lower()}")
    if env.get("INTENT_CLEAN") != "yes":
        reasons.append(f"INTENT_CLEAN is {env.get('INTENT_CLEAN') or 'missing'}, not yes: commit c1/intent and "
                       f"c1/yang first ({stage} runs only from the committed intent)")
    intent = env.get("INTENT", K.DEFAULT_INTENT)
    if intent != K.DEFAULT_INTENT:
        reasons.append(f"INTENT is {intent}: {stage} runs only from {K.DEFAULT_INTENT}")
    return reasons


def reviewed_differences(saved, new):
    """What differs between the saved plan.json and the new plan (empty list = the same plan)."""
    out = []
    for key in sorted(set(saved) | set(new)):
        a, b = saved.get(key), new.get(key)
        if a == b:
            continue
        if isinstance(a, list) and isinstance(b, list):
            only_saved = [x for x in a if x not in b]
            only_new = [x for x in b if x not in a]
            out.append(f"{key}: {len(only_saved)} only in the saved plan, {len(only_new)} only in the new plan"
                       + ("" if only_saved or only_new else " (same items, other order)"))
            for x in only_saved:
                out.append(f"    saved only: {_short(x)}")
            for x in only_new:
                out.append(f"    new only:   {_short(x)}")
        elif isinstance(a, dict) and isinstance(b, dict):
            for k in sorted(set(a) | set(b)):
                if a.get(k) != b.get(k):
                    out.append(f"{key}.{k}: saved {_short(a.get(k))}, new {_short(b.get(k))}")
        else:
            out.append(f"{key}: saved {_short(a)}, new {_short(b)}")
    return out


def _short(x):
    if isinstance(x, dict) and "op" in x:
        return P.action_line(x)
    if isinstance(x, dict) and "argv" in x and "action" in x:
        return P.command_text(x["argv"])
    return json.dumps(x, sort_keys=True)


def run_command(argv, env):
    """The real runner: one write command, no shell, from the repo root. Returns (exit code, stdout, stderr)."""
    p = subprocess.run(argv, cwd=REPO, env=dict(os.environ, **env) if env else None, capture_output=True, text=True)
    return p.returncode, p.stdout, p.stderr


def c3_values_check(build):
    """Design 6.3 / N3 while C3's script cannot read POLICY_ENV: the rendered policy.env values must equal
    c3/policy.env's, because C3's script reads only c3/policy.env. Returns a refusal reason, or None."""
    if K.C3_POLICY_ENV_SUPPORTED:
        return None
    keep = lambda d: {k: v for k, v in d.items() if k in K.POLICY_ENV_KEYS}     # noqa: E731
    rendered = keep(P.read_env_values(os.path.join(build, "policy.env")))
    c3 = keep(P.read_env_values(P.C3_POLICY_ENV))
    if rendered == c3:
        return None
    diffs = [k for k in K.POLICY_ENV_KEYS if rendered.get(k) != c3.get(k)]
    return ("C3's script would read c3/policy.env, which differs from the rendered policy.env in " + ", ".join(diffs)
            + ": policy change needs c3-policy-env-override.diff (C3) (design N3)")


def execute(record, build, run=run_command, out=print, values_check=c3_values_check):
    """Run record["writes"] in order, then record["c3_call"] once. Stop at the first failure.
    Returns True if every command succeeded. run(argv, env) -> (rc, stdout, stderr) is replaceable (tests)."""
    steps = [(w["action"], w["argv"], None) for w in record["writes"]]
    call = record.get("c3_call")
    if call:
        steps.append(("C3 area: one call of C3's script (design 6.3)", call["argv"], call["env"]))
    n = len(steps)
    applied = []
    for i, (action, argv, env) in enumerate(steps, 1):
        text = P.command_text(argv, env)
        out(f"[{i}/{n}] {action}")
        if env is not None:                              # C3's script: check the policy values again first (N3)
            reason = values_check(build)
            if reason:
                fail_report(out, i, n, action, text, None, reason, applied, steps[i:], refused=True)
                return False
        out(f"  + {text}")
        rc, so, se = run(argv, env)
        for line in (so or "").splitlines():
            out(f"  | {line}")
        for line in (se or "").splitlines():
            out(f"  ! {line}")
        out(f"  (exit={rc})")
        if rc != 0:
            fail_report(out, i, n, action, text, rc, (se or "").strip() or "(no stderr)", applied, steps[i:])
            return False
        applied.append(text)
    return True


def fail_report(out, i, n, action, text, rc, why, applied, rest, refused=False):
    out("")
    out(f"APPLY FAILED (exit 1) at command {i} of {n}: {action}")
    out(f"  command: {text}")
    if refused:
        out(f"  not run: {why}")
    else:
        out(f"  exit: {rc}")
        out(f"  stderr: {why}")
    out(f"Applied ({len(applied)}):")
    for t in applied:
        out(f"  {t}")
    out(f"Not applied ({len(rest)}):")
    for _action, argv, env in rest:
        out(f"  {P.command_text(argv, env)}")
    out(NO_ROLLBACK)


class Tee:
    """Print to the terminal and keep every line for BUILD_DIR/apply.log."""
    def __init__(self):
        self.lines = []

    def __call__(self, line=""):
        print(line, flush=True)
        self.lines.append(line)


def apply_main(argv, env=os.environ, out=None):
    reviewed = "--reviewed" in argv
    args = [a for a in argv if a != "--reviewed"]
    if len(args) > 1:
        print("usage: python3 c4/apply.py [--reviewed] [BUILD_DIR] | --guard-only", file=sys.stderr)
        return 2
    build = args[0] if args else K.BUILD_DIR
    out = out or Tee()
    rc = _apply(reviewed, build, env, out)
    if isinstance(out, Tee):
        with open(os.path.join(build, "apply.log"), "w", encoding="utf-8", newline="\n") as f:
            f.write("\n".join(out.lines) + "\n")
    return rc


def _apply(reviewed, build, env, out):
    out(f"-- APPLY{' --reviewed' if reviewed else ''}: {build}/ onto the live network")
    reasons = guard(env)
    if reasons:
        out("APPLY REFUSED (exit 1): committed-intent guard (design 2). Nothing was written.")
        for r in reasons:
            out(f"  - {r}")
        return 1
    plan_json = os.path.join(build, "plan.json")
    rc, plan, record = _plan(build, out)
    if rc == 2:
        out("APPLY ERROR: PLAN could not run (exit 2). Nothing was written.")
        return 2
    if rc == 1:
        if os.path.exists(plan_json):
            os.remove(plan_json)
        out("APPLY REFUSED (exit 1): PLAN refused (reasons above). Nothing was written.")
        return 1
    if reviewed:
        if not os.path.exists(plan_json):
            out(f"APPLY REFUSED (exit 1): --reviewed, but there is no saved {plan_json}: run bash c4/pipeline.sh plan "
                f"first, review it, then apply --reviewed. Nothing was written.")
            return 1
        with open(plan_json, encoding="utf-8") as f:
            saved = json.load(f)
        diffs = reviewed_differences(saved, record)
        if diffs:
            out(f"APPLY REFUSED (exit 1): network or intent changed since PLAN, run plan again. The new plan differs "
                f"from the reviewed {plan_json} in:")
            for d in diffs:
                out(f"  {d}")
            out("Nothing was written.")
            return 1
        out(f"--reviewed: the new plan equals the reviewed {plan_json} (actions, commands, C3 call, build files, "
            f"commit).")
    unexpected = record["unexpected"]
    if not record["actions"]:
        out("APPLY: nothing to apply (no write command run).")
        ok = True
    else:
        out(f"-- APPLY: {len(record['writes'])} write command(s) (C2 network, C4 API settings) in write order"
            + (", then C3's script once" if record.get("c3_call") else ", C3's script not needed"))
        ok = execute(record, build, out=out)
    if os.path.exists(plan_json):                       # a reviewed plan is applied once (design 6.1)
        os.remove(plan_json)
        out(f"removed {plan_json}")
    if not ok:
        return 1
    if record["actions"]:
        out(f"APPLY OK: {len(record['writes'])} write command(s)"
            + (" and C3's script" if record.get("c3_call") else "") + " succeeded.")
    if unexpected:
        out(f"APPLY: {len(unexpected)} unexpected object(s) remain; APPLY never touches them, VERIFY fails on them "
            f"(exit 3, design N7):")
        for a in unexpected:
            out(f"  {P.action_line(a)}")
    out("next: bash c4/pipeline.sh verify")
    return 3 if unexpected else 0


def _plan(build, out):
    """plan.make_plan with its printed lines sent through out (so they go into apply.log too)."""
    import contextlib
    import io
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc, plan, record = P.make_plan(build)
    for line in buf.getvalue().splitlines():
        out(line)
    return rc, plan, record


def main(argv):
    if argv == ["--guard-only"]:
        reasons = guard(os.environ)
        if reasons:
            print("APPLY REFUSED (exit 1): committed-intent guard (design 2). Nothing was written.")
            for r in reasons:
                print(f"  - {r}")
            return 1
        return 0
    lock = None
    if not LK.held():
        lock = LK.take()
        if lock is None:
            print(f"APPLY ERROR: {LK.BUSY}")
            return 2
    try:
        return apply_main(argv)
    finally:
        if lock is not None:
            lock.close()


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except Exception:                                   # a bug, not a refusal: report "could not run"
        import traceback
        traceback.print_exc()
        print("APPLY ERROR: unexpected failure (exit 2, could not run).")
        sys.exit(2)

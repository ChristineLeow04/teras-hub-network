#!/usr/bin/env python3
"""C4 stage 6, DRIFT: does the live network still match the COMMITTED intent? REPORT ONLY (c4/DESIGN.md section 8).

Usage (inside the network container teras-c4, from the repo root; c4/run.sh drift runs the guard, CHECK and RENDER
first, all under the pipeline lock):
    python3 c4/drift.py [BUILD_DIR]        BUILD_DIR = folder RENDER wrote (default c4/build)
    python3 c4/drift.py --guard-only       only the committed-intent guard (c4/run.sh runs it before CHECK)

What it does:
    1. Committed-intent guard (the same as APPLY's, design 2): refuses (exit 1) unless COMMIT is set, INTENT_CLEAN is
       "yes" and INTENT is the default intent, because drift is measured against the committed intent only.
    2. Takes the pipeline lock (c4/lock.py) unless c4/run.sh already holds it for the whole stage.
    3. PLAN's comparison (plan.make_plan, read-only), printed under the header "DRIFT": every difference with the
       commands "bash c4/pipeline.sh apply" would run, and every unexpected object.
    4. Writes NOTHING: no network write, and no plan.json (a plan saved for "apply --reviewed" is left as it is).
       Correcting is a separate, deliberate step: bash c4/pipeline.sh apply (design Q22: report only).

Exit codes (c4/run.sh, design N6): 0 = no drift; 3 = drift found or unexpected objects present;
1 = refused (the guard, or PLAN refused: every reason printed); 2 = could not run (missing build file, lock busy,
a live read failed, a crash).
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import apply as A                      # noqa: E402  (the committed-intent guard)
import constants as K                  # noqa: E402
import lock as LK                      # noqa: E402
import plan as P                       # noqa: E402

FIX = "bash c4/pipeline.sh apply"


def guard_main():
    reasons = A.guard(os.environ, "DRIFT")
    if reasons:
        print("DRIFT REFUSED (exit 1): committed-intent guard (design 2). Nothing was compared.")
        for r in reasons:
            print(f"  - {r}")
        return 1
    return 0


def drift_main(argv):
    if len(argv) > 1:
        print("usage: python3 c4/drift.py [BUILD_DIR] | python3 c4/drift.py --guard-only", file=sys.stderr)
        return 2
    build = argv[0] if argv else K.BUILD_DIR
    if guard_main() != 0:                             # again, when started on its own
        return 1
    rc, plan, record = P.make_plan(build, label="DRIFT")
    if rc == 2:
        print("DRIFT ERROR: the comparison could not run (exit 2, could not run).")
        return 2
    if rc == 1:
        print("DRIFT REFUSED (exit 1): the comparison was refused (reasons above). Nothing was changed.")
        return 1
    changes, unexpected = record["actions"], record["unexpected"]
    if not changes and not unexpected:
        print(f"DRIFT: none. The live network matches the committed intent ({record['unchanged']} resources "
              f"unchanged). Nothing was changed (exit 0).")
        return 0
    print(f"DRIFT FOUND (exit 3): {len(changes)} difference(s) from the committed intent, {len(unexpected)} "
          f"unexpected object(s). Report only: nothing was changed, no plan.json was written.")
    if changes:
        print(f"  To restore the committed intent: {FIX} (it plans again and runs the commands shown above).")
    if unexpected:
        print("  Unexpected objects are never deleted by the pipeline (design P1): remove them by hand.")
    return 3


def main(argv):
    if argv == ["--guard-only"]:
        return guard_main()
    lock = None
    if not LK.held():
        lock = LK.take()
        if lock is None:
            print(f"DRIFT ERROR: {LK.BUSY}")
            return 2
    try:
        return drift_main(argv)
    finally:
        if lock is not None:
            lock.close()


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except Exception:                                   # a bug, not a refusal: report "could not run"
        import traceback
        traceback.print_exc()
        print("DRIFT ERROR: unexpected failure (exit 2, could not run).")
        sys.exit(2)

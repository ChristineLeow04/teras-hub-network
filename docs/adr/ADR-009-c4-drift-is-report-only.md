# ADR-009: C4 — Drift Is Report Only

- Status: Accepted
- Date: 2026-12-06
- Component: C4 — A safe change pipeline (extra ADR; ADR-004 covers where the pipeline runs, ADR-008 who writes what)
- Author: DaoPhang
- Design: `c4/DESIGN.md` §8 (DRIFT), design question Q22

## Context

The brief asks that hand changes to the network are detected. C4's DRIFT stage (`bash c4/pipeline.sh drift`, M6)
compares the committed intent with the live network, using PLAN's comparison, and prints every difference with the
commands APPLY would run. The question: **when DRIFT finds a difference, does the pipeline only report it, or does it
also correct it?**

## Options considered

| Option | How it works | For | Against |
|---|---|---|---|
| **A. Report only (chosen)** | DRIFT prints the differences and exits 3. It writes nothing (no network write, no `plan.json`). A person runs `bash c4/pipeline.sh apply` to restore the intent. | A hand fix made during an emergency stays in place until someone decides to undo it. Nothing changes the network without a person starting APPLY, which keeps APPLY the only stage that writes. The fix is one command. | Drift stays until someone acts on the report. |
| B. Report and correct | DRIFT runs APPLY itself whenever it finds a difference. | The network goes back to the intent with no human step. | It can undo an emergency hand fix (for example a route metric changed by hand to move traffic off a failing path) before the intent is updated. DRIFT would become a second stage that writes. It still cannot remove unexpected objects (P1), so a person is needed for those anyway. |
| C. Scheduled check with a warning | DRIFT (option A) runs on a timer and raises a warning. | Drift is noticed without anyone running the command. | It needs C5's monitoring and a place to send the warning. This is an addition to A, not a replacement: it can be added later without changing DRIFT. |

## Decision

**Option A, report only** (DaoPhang, design question Q22, confirmed after M6, 2026-12-06):

- `bash c4/pipeline.sh drift` reports and exits `0` (no drift) or `3` (drift or unexpected objects); `1` refused, `2`
  could not run. It runs only from the committed intent (the same guard as APPLY).
- To correct drift, a person runs `bash c4/pipeline.sh apply`. Unexpected objects are never deleted by the pipeline
  (P1) and are removed by hand.

Reasons:

1. The lecturer has not answered whether detection and reporting is enough (plan §11, question 4).
2. Automatic correction could undo an emergency hand fix before the intent is updated to match it.
3. The fix is one command: every hand change in `c4/tests/test_plan_drift.sh` that APPLY can correct was corrected by
   one `bash c4/pipeline.sh apply`.

## Evidence

- `c4/evidence/plan-hand-changes.txt`: each hand change reported by `drift` (exit 3, with the exact differences), then
  undone by one `apply`; PLAN was empty and VERIFY passed after each. The one exception is the extra nft chain (an
  unexpected object): `apply` leaves it in place by design, and it is removed by hand.
- `c4/evidence/pipeline-drift.txt`: DRIFT on an unchanged network (exit 0), no `plan.json` written, and the network
  identical before and after (`c4/tests/test_drift_live.sh`).

## Consequences

- Cost: drift stays until a person runs `apply`. Someone has to read the report (or, later, a C5 warning).
- APPLY stays the only stage that writes to the network.
- We would change this decision if the lecturer requires automatic correction, or if C5 needs it (for example a
  scheduled correction as part of its automatic fix). Then DRIFT would call APPLY (option B), probably with a list of
  object kinds it may correct on its own. A scheduled check with a warning (option C) can be added at any time
  without changing this decision.

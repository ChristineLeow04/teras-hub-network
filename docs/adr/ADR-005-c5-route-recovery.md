\# C5 — Restore a missing R1 route through C4



\## Context

All four links could report healthy while the start-up network had

100% packet loss. R1 was missing its return route to VTEP A.



\## Options

1\. Alert the operator and let them repair the route through C4.

2\. Ask C4 to restore the missing route automatically when the monitor

&#x20;  detects the fault and the plan contains only that repair.



\## Decision and evidence

We chose option 2 for this specific fault. In the lab, C5 requested

the repair through C4, VERIFY passed, and packet loss returned to 0%.

A healthy network requested no repair. When we removed routes from

both R1 and R2, C5 refused the two-change plan.



\## Trade-offs

The lab script makes at most one attempt per run and requires

`--apply`. It covers the tested R1 route. A wider failure needs an

operator. Before using this on a shared network, we would add a way

for C4 to confirm that the plan C5 approved is the exact plan applied,

even if another operator runs PLAN at the same time.


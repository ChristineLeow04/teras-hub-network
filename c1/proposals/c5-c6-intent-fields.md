# Proposal: C5 and C6 fields in the Teras Hub intent

Status: **draft, not yet sent**. From: DaoPhang (C1). To: the C5 and C6 owners.
Nothing here is in the YANG module yet. It is added only after C5 and C6 agree the names, types and ranges.

The intent (`c1/intent/teras-hub.yaml`) is the single source of truth, checked by the YANG module
`c1/yang/teras-hub-intent.yang` before anything reaches the network. If your settings live there, a wrong value
(for example a cooldown of 0, or auto-fix turned on with no retry limit) is rejected before it is used.

This proposal gives **field names, types and descriptions only**. It has **no values**. Every range is open:
"to agree with C5" or "to agree with C6". Please change, remove or add any field.

## C5: monitoring and one automatic fix

Where the fields come from: `c2/INTEGRATION.md` §5 "Proposed C5 Recovery Policy" (retry limit and cooldown,
"Do not automatically switch traffic to R2" when R2 is unhealthy, "Raise a critical alert" when both are
unhealthy) and §7 "Monitoring intervals, retry limits and cooldown".

```
container monitoring
  leaf check-interval           uint32, seconds      how often each underlay path (r1, r2) is checked
                                                     range: to agree with C5
  leaf failure-threshold        uint32, count        consecutive failed checks before a path counts as unhealthy
                                                     range: to agree with C5
  leaf recovery-threshold       uint32, count        consecutive good checks before a path counts as healthy again
                                                     range: to agree with C5
  container auto-fix
    leaf enabled                boolean              whether C5 may request the route change through C4 at all
                                                     default: to agree with C5
    leaf max-retries            uint32, count        retry limit for one incident (INTEGRATION.md §5 step 2)
                                                     range: to agree with C5
    leaf cooldown               uint32, seconds      minimum time between two automatic changes (§5 step 2)
                                                     range: to agree with C5
    leaf require-healthy-backup boolean              never switch to an unhealthy backup (§5 "If R2 is unhealthy")
                                                     to agree with C5 whether this is a setting or always true
  container alert
    leaf target                 string               where alerts go (a log file, a webhook name, ...)
                                                     format: to agree with C5; never a secret (no tokens or URLs with keys)
```

Possible YANG rules once the values are agreed (examples of the kind of check, not values):
- `cooldown` must be greater than 0 when `auto-fix/enabled` is true;
- `max-retries` must be set when `auto-fix/enabled` is true.

## C6: security

Where the fields come from: the C1/C4 plan's list of threats to the pipeline ("leaked token, someone pushing bad
intent, someone switching fail mode by hand"). C6 has not started, so this is only a list of questions in field form.

```
container security
  leaf drift-check-interval     uint32, seconds      how often the pipeline compares live state with the intent
                                                     (catches, for example, fail mode switched by hand)
                                                     range: to agree with C6
  leaf drift-action             enumeration          what to do on drift: alert only, or re-apply the intent
                                                     values: to agree with C6
  leaf api-token-env            string               NAME of the environment variable that holds the pipeline's API
                                                     token (the token itself is never in the intent or in Git)
                                                     name format: to agree with C6
  leaf-list allowed-approver    string               who may approve an intent change before APPLY
                                                     format: to agree with C6
```

## What I need back

1. From C5: keep, change or drop each field above; the range (and any default) for each one.
2. From C6: which threats C6 covers, and which of these fields (or others) C6 wants in the intent.
3. From both: confirmation that the automatic fix changes the network **only through the C4 pipeline**
   (`c2/INTEGRATION.md` §4: "C4 should be the only automated writer responsible for approved route configuration changes").

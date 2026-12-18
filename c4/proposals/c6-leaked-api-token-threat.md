# Proposal for C6: threat entry "a leaked API token" (curveball, ADR-012)

For the C6 owner to review and, if they agree, add to `c6/README.md` themselves (C4 never edits `c6/`). DaoPhang sends
this. It follows the existing table in `c6/README.md` (Risk, Possible damage, Impact) and adds a protection paragraph.

## Proposed row for the risk table

| Risk | Possible damage | Impact |
|---|---|---|
| An API token is leaked (for example in a public repository) | Whoever holds it can call the C4 network API with its role: read the plan (topology and addresses) with a `viewer` token, or run APPLY with a `netops` token. | High |

## Proposed protection paragraph

The C4 network API (ADR-012) limits what a leaked token can do and records what it did:

- Every token expires after the intent's `api/token-lifetime` (900 s). The YANG module rejects an intent with a
  lifetime above 3600 s or without one (`c1/tests/bad-api-token-lifetime-too-long.yaml`, `bad-api-no-token-lifetime.yaml`).
- A token is revoked by adding its ID to the intent's `api/revoked-token` and running the pipeline; a request with it
  then gets 401.
- A `viewer` token cannot apply (403). A `netops` token can only apply the commit a member approved on the host
  (`bash c4/pipeline.sh approve`); a request cannot send its own intent.
- Every request is logged in `c4/build/api/audit.log` with the token ID (never the token), so the group can see what a
  leaked token was used for.
- Client secrets are in `c4/.env`, which `.gitignore` excludes; the intent holds only the variable names, and YANG
  rejects a `secret-env` value that is not a variable name (`bad-api-secret-in-intent.yaml`).

Tests: `c4/tests/test_api_rules.py` and `c4/tests/test_api_live.sh`.

## Questions for the C6 owner

1. Do you want this row, or a different wording or impact level?
2. Should C6 also list the remaining limit from ADR-012: the API is reachable only inside `teras-c4`, so a shell in the
   container (or the host CLI) is not covered by tokens?
3. ADR-006 names a CI secret scanner as the next step. Do you want to propose one now (it would stop a leak like this
   one before it is public)? It needs files outside `c1/` and `c4/`, so it is the group's decision.

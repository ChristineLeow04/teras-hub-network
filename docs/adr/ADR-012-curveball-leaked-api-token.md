# ADR-012: Curveball — A Leaked API Token

- Status: Accepted
- Date: 2026-12-18
- Component: C4 — A safe change pipeline, with C1 (intent schema) and C6 (security); extra ADR for the Step 3 curveball
- Author: DaoPhang (decisions); drafted with Claude Code
- Group: the plan was shared with the group and agreed on 2026-12-18

## Context

Group 1's curveball (released Fri 18 Dec, Week 10): a contractor found one of our API tokens in a public repository.
It was visible for three days; we must assume it was used. Scheduled network changes must continue while we
investigate. The exercise suggests a private lab with a dummy token and a mock incident log (a read at 09:00, a
change at 09:05), and asks what we can prove the token was used for, and what we must know before telling operations
that the next change can go ahead.

**Cause (what was wrong in our design).** The C4 API was planned in `docs/design.md` section 11 (M8: `POST
/api/v1/auth/token`, Bearer tokens, roles `netops` and `viewer`) but never built, and the plan gave tokens **no
lifetime, no revocation and no audit trail**. Had it been built as planned, a token found three days later would still
work, and nothing would record what it did. Our only guard against leaks was C6's pre-commit hook (ADR-006), which
runs only in clones where someone turned it on and matches a few patterns; ADR-006 already named a CI scanner as the
next step. The pipeline itself (`bash c4/pipeline.sh`) has no login at all: anyone with a shell runs it.

## Options considered

| Option | How it works | For | Against |
|---|---|---|---|
| A. Revoke and reissue by hand | When a leak is found, an operator deletes the token and makes a new one. | Quick; no code. | A one-time change by hand with nothing to stop it happening again (the brief caps this at 1 of 4 marks). Proves nothing about what the token did. Tokens still never expire. |
| **B. Short-lived, scoped, audited tokens, settings in the intent (chosen)** | A minimal API (Python standard library) in `teras-c4`. A token lasts the intent's `token-lifetime` (900 s; YANG allows 60 to 3600 s). Each token has an ID; the audit log records every request with the ID. Roles limit what a token may run. A token is revoked by adding its ID to the intent's `api/revoked-token` and running the pipeline. APPLY through the API runs only a commit a member approved on the host. | A leaked token stops working by itself within 15 minutes. The audit log answers "what did it do". A stolen `netops` token can only apply what a member committed and approved. The fix goes intent -> check -> render -> plan -> apply -> verify like every other change, and CHECK rejects an intent with long-lived tokens. | The most code (API, client, wrapper, tests). The API is new attack surface. Revoking through the pipeline takes one pipeline run. |
| C. CI secret scanner | A scanner runs in CI on every push and blocks tokens. | Stops many leaks before they are public; runs for everyone, unlike the hook. | Does nothing once a token is out (it could not have helped here: the token was already public). Needs CI files outside `c1/` and `c4/`. It complements B; it does not replace it. |
| D. No API | Keep only the host CLI. | Nothing to leak. | Switching off the part that failed (not accepted by the brief), and the brief asks for changes through an API (plan blocker 7). |

## Decision

**Option B** (DaoPhang, 2026-12-18; group agreed the plan the same day). The parts, each decided by DaoPhang:

| Question | Decision |
|---|---|
| API size | Minimal HTTP API in `c4/`, Python standard library only (no new package in the image): login, roles, audit log, and plan, verify, drift and apply endpoints that call the existing stages (`c4/api.py`, `c4/api_auth.py`). |
| Token settings | In the intent: new optional container `api` (`token-lifetime`, `client` with `role` and `secret-env`, `revoked-token`) in the unreleased YANG revision 2026-12-12 (`c1/yang/teras-hub-intent.yang`). |
| Token lifetime | 900 s (15 minutes). YANG range 60..3600 s, with our own error-message. |
| Revocation | Through the intent: add the token ID (from the audit log) to `api/revoked-token`, commit, approve, apply. |
| Settings path | Like the network: RENDER writes `c4/build/api-settings.json`; PLAN shows `~ update api-settings`; APPLY installs `c4/build/api/settings.json`; VERIFY checks the running API serves it; DRIFT reports a hand edit. |
| Committed intent | Host command `bash c4/pipeline.sh approve` (git runs only on the host) copies `c1/intent` and `c1/yang` at HEAD into `c4/build/approved/<commit>/` with their SHA-256. The API runs APPLY and DRIFT only while the files on disk are exactly those. |
| Issuing tokens | `POST /api/v1/auth/token` with a client name and secret. Secrets are in `c4/.env` (never in Git; `c4/.env.example`), named by the intent's `secret-env`. |
| Reach | 127.0.0.1 inside `teras-c4` only; `--network none` and ADR-004 unchanged. Clients run through `docker exec` (`c4/api.sh`). |
| Storage | `c4/build/api/` (gitignored): `tokens.json` holds only the SHA-256 of each token's secret part; `audit.log` one JSON line per request, with the token ID, never the token. |
| C5 | Does not call the API for now. |

Roles: `viewer` may run plan, verify and drift; `netops` may also run apply (`constants.API_ROLE_STAGES`).

## How this answers the two questions

**What can we prove the token was used for?** Every request is one audit line: time, token ID, client, role,
endpoint, HTTP status, the stage's exit code and the approved commit. For the mock incident: the 09:00 read is a
`GET /api/v1/plan` line (information leak, no change). The 09:05 change is a `POST /api/v1/apply` line: with a `viewer`
token it is `403` (proof nothing changed); with a `netops` token it ran only the approved commit named in the line,
and DRIFT shows whether the network still matches it. Limit: the log cannot see actions outside the API (a shell in
the container, or the host CLI); a token gives API access only.

**Before telling operations the next change can go ahead:** the leaked ID is in `api/revoked-token` and applied (a
request with it gets 401); the pipeline has a new token (it logs in for every run anyway); every audit line with the
leaked ID is reviewed; every intent commit since the leak is known; DRIFT reports nothing; VERIFY passes. Scheduled
changes keep running throughout, because issuing a new token is part of every run.

## Evidence (real runs, 2026-12-18, `teras-hub-runner:1`, libyang 2.1.148)

- C1 schema tests: `sh c1/tests/run_tests.sh` PASS 45 / FAIL 0, including five new `c1/tests/bad-api-*.yaml`; for
  example `bad-api-token-lifetime-too-long.yaml` (259200 s, the leak window) is rejected with "A token must expire
  within one hour ..." (commit `d0cdf6b`).
- `python3 c4/tests/test_api_rules.py` PASS 40 / FAIL 0: expiry at exactly 900 s, the 3-day-old token refused, a lower
  lifetime cutting issued tokens, a revoked ID refused, viewer refused apply (403), approval refused after an edit,
  PLAN's `api-settings` actions, no secret in the stage environment.
- Live in `teras-c4` (commit `8d146d3`): `bash c4/pipeline.sh plan` showed one action, `+ create api-settings`; `apply`
  installed it; `bash c4/pipeline.sh verify` passed 11 checks, including check 10 (the API serves the installed
  settings and refuses a wrong secret); `bash c4/tests/test_api_live.sh` PASS 10 / FAIL 0 (viewer 403 on apply, 409
  without approval, forged token logged with its ID, no secret in the audit log, token store or process list).
- `bash c4/tests/run_all.sh` at commit `8d146d3`: 24 of 24 suites passed, including `test_plan_drift.sh` case 18 (the
  token lifetime raised to 259200 s by hand in the running API's settings: DRIFT showed `~ update api-settings ...
  token-lifetime 259200 -> 900`, one apply put it back, VERIFY passed).
- `c4/evidence/curveball-leaked-token.txt` (`bash c4/demo_leaked_token.sh`, commits `4f16262` and `b5beea4`): two
  dummy tokens "leak" (only their IDs are printed). Viewer: read 200, change 403. Netops: read 200, change 200 but only
  the approved commit (nothing to apply), and 409 while the intent on disk has an unapproved edit. The audit lines of
  both IDs, and DRIFT none: proof of what they did. Revocation through the intent (commit `4f16262`: plan
  `~ update api-settings ... revoke`, applied through the API with a new netops token, VERIFY 11 checks): both get
  401 "token revoked", a new token works. CHECK rejects a 3-day lifetime and a secret in the intent. After 900 s,
  `git revert` (commit `b5beea4`): the tokens get 401 "token expired"; PLAN empty, DRIFT none.
- `c1/evidence/schema-tests.txt`: the five `bad-api-*.yaml` rejected for their own rule, PASS 45 / FAIL 0 in the
  pipeline image (libyang 2) and in the libyang 3 reference run; `c1/evidence/schema-update.txt`: `pyang --check-update-from` the 2026-12-06 revision passes.

## Consequences

- Cost: about 1,130 lines in six new files in `c4/` (API, rules, client, wrapper and their two test suites), changes to
  RENDER, PLAN, APPLY, VERIFY, bootstrap and `pipeline.sh`, and a new optional container in the YANG module. A revocation
  needs a commit and a pipeline run (minutes), although tokens expire on their own in 15 minutes. VERIFY's check 10
  logs one refused login per run, which a reader of the audit log must not mistake for an attack.
- The API is reachable only inside `teras-c4`, so anyone who can call it can also run the CLI there. The tokens limit
  and record what API callers do; they do not protect against a shell in the container or on the host.
- Client secrets live in plain text in `c4/.env` on the host. Changing one means editing `c4/.env` and
  `bash c4/api.sh restart`; that step is outside the pipeline.
- The audit log is in `c4/build/` (gitignored), so it is lost if that folder is deleted; evidence copies the real lines.
- We would change this decision if: the API must be reachable from outside `teras-c4` (then TLS and a published port,
  changing ADR-004); C5 needs to call it (a role for C5); the lecturer asks for immediate revocation (an endpoint as
  well as the intent list); or the group adds a CI scanner (option C), which we would add next to B.

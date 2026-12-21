# Proposals for other components

Claude Code never edits `c2/` or `c3/` (see `CLAUDE.md`). Changes we need there are kept here as diffs
and notes. DaoPhang sends them, and the folder's owner decides and applies them.

| File | For | What it does | Status |
|---|---|---|---|
| `c3-policy-env-override.diff` | C3 | 4 scripts read `${POLICY_ENV:-$HERE/../policy.env}`, so the pipeline can pass `c4/build/policy.env` (blocker 1). Default behaviour is unchanged. | **applied by C3** (2c179df, `team-c2-c3-integration`; merged into `c1-c4` 2026-12-12) |
| `c2-iot-bridge-parameter.diff` | C2 | `test_topology.sh` reads the IoT bridge from `IOT_BRIDGE_EXPECTED` (default `br-iot`), and `check_bridge` also accepts OVS ports. With `ovs-iot`, Way 2 gives 30/30 instead of 28/30 (blocker 2). | **applied by C2** (8681445, `team-c2-c3-integration`; merged into `c1-c4` 2026-12-12) |
| `note-c2-c3-line-endings.md` | C2 and C3 | the one-time refresh step after `.gitattributes` reaches main | not yet sent |
| `root-readme-rebuild.md` | the whole group | a "Rebuild the network" section for the root README (plan blocker 9), tested by C4's M7 (`c4/evidence/pipeline-rebuild.txt`) | superseded: the root README on `main` has its own "Rebuild the network" section |
| `c6-leaked-api-token-threat.md` | C6 | the threat entry "a leaked API token" and its protection paragraph for `c6/README.md` (curveball, ADR-012) | not yet in `c6/README.md` on `main` (2026-12-21) |

## How the diffs were tested (scratch copy, 2026-12-05; not evidence)

Throwaway alpine:3.20 containers, with the diffs applied to a scratch copy of `c2/` and `c3/`:

- C2: baseline network, default → 30/30. Baseline with `IOT_BRIDGE_EXPECTED=ovs-iot` → 28/30 (correctly fails).
  Way 2, default → 28/30 (unchanged). Way 2 with `IOT_BRIDGE_EXPECTED=ovs-iot` → 30/30.
- C3: `POLICY_ENV` pointing to a copy → Way 2 applies and `test_policy.sh` gives 7/7. With the copy changed to
  also allow TCP 23, the telnet flow appears, which proves the override is read.

Owners can check that a diff applies without changing anything: `git apply --check c4/proposals/<file>.diff`.

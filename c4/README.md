# Teras Hub — C4 A safe change pipeline

Owner: DaoPhang. Plan: [docs/plan/C1-C4-Task-Breakdown.md](../docs/plan/C1-C4-Task-Breakdown.md) (section 5).
Design: [DESIGN.md](DESIGN.md) (v4, final; field-by-field mapping in [docs/render-mapping.md](docs/render-mapping.md),
diagram in [docs/diagram.md](docs/diagram.md)).
Decisions: [ADR-004](../docs/adr/ADR-004-c4-where-the-pipeline-runs.md) (where the pipeline runs and how it is started),
[ADR-008](../docs/adr/ADR-008-c4-who-writes-the-c3-area.md) (C4 writes the C2 area, C3's `apply.sh` writes the C3 area).

Every change to the network goes CHECK -> RENDER -> PLAN -> APPLY -> VERIFY, starting from the intent in
`c1/intent/teras-hub.yaml`. C4 reads the intent and the YANG module from `c1/`; it never keeps its own copy.
Done so far: **M0** (image and bootstrap), **M1** (CHECK), **M2** (RENDER). PLAN, APPLY, VERIFY and DRIFT come next.

## Layout

| Path | What | Status |
|---|---|---|
| `DESIGN.md`, `docs/` | the C4 design (v4) and its RENDER mapping and diagram | design |
| `runner/Dockerfile` | the pipeline image `teras-hub-runner:1`: every tool C2, C3 and C1 need, pinned | M0 |
| `bootstrap.sh` | host: build the image, (re)create the network container `teras-c4`, build the network (C2) and apply C3 Way 2 | M0 |
| `pipeline.sh` | host wrapper: committed-intent guard, then `run.sh <stage>` in a throwaway container | M0 |
| `run.sh` | entry point inside the container: `check`, `render` | M0-M2 |
| `check.sh` | CHECK: `c1/validate.py` (YANG), then `c1/semantic_check.py` | M1 |
| `render.py` | RENDER: `build/policy.env`, `build/apply.env`, `build/routes` | M2 |
| `constants.py` | values the pipeline needs that are not in the intent (`datapath_type`, OpenFlow 1.3, table names, ...) | M2 |
| `tests/` | `test_check.sh`, `test_check_untouched.sh`, `test_render_rules.py`, `test_render.sh`, `test_render_live.sh` | M1-M2 |
| `make_evidence.sh` | regenerates every file in `evidence/`, printing the exact commands | M0-M2 |
| `proposals/` | diffs and notes for C2 and C3 (never applied by us; DaoPhang sends them) | not yet sent |
| `build/` | generated files (gitignored by the `build/` line in `.gitignore`) | |
| `evidence/` | real output only | per milestone |

## How to run

From the repo root, in **Git Bash** (or any bash with Docker). The repo path contains spaces; the scripts quote it.

```sh
bash c4/bootstrap.sh                 # build the image, create teras-c4, build the network, apply C3 Way 2
bash c4/pipeline.sh check            # CHECK the intent (no network needed)
bash c4/pipeline.sh render           # CHECK, then RENDER into c4/build/
INTENT=c1/tests/bad-fail-mode-standalone.yaml bash c4/pipeline.sh check    # a bad intent: exit 1
bash c4/make_evidence.sh             # regenerate all evidence (re-creates teras-c4 first)
```

- `CONTAINER=<name>` uses another container name. `bootstrap.sh` labels the containers it creates
  (`teras-hub.managed-by=c4-bootstrap`). It stops instead of touching a container without that label, such as a
  teammate's `teras-c2`.
- CHECK and RENDER run in `docker run --rm --pull never --network none`, with the repo mounted read-only and only
  `c4/build/` writable. `teras-c4` is mounted the same way, also with `--network none`: nothing is downloaded at
  runtime, and nothing can be written into `c2/` or `c3/`.
- `pipeline.sh` passes `COMMIT` and `INTENT_CLEAN` (`yes` if `c1/intent`, `c1/yang` and `INTENT` have no uncommitted
  changes) into the container, and `run.sh` prints them on every run. Started without the wrapper, they show
  `MISSING`. CHECK and RENDER only report them; APPLY will refuse to run without them (ADR-004, to be reviewed at M8).

Tests, all from the repo root:

```sh
docker run --rm --network none -v "$(pwd -W):/workspace:ro" -w /workspace teras-hub-runner:1 sh c4/tests/test_check.sh
docker run --rm --network none -v "$(pwd -W):/workspace:ro" -w /workspace teras-hub-runner:1 python3 c4/tests/test_render_rules.py
docker run --rm --network none -v "$(pwd -W):/workspace:ro" -v "$(pwd -W)/c4/build:/workspace/c4/build" -w /workspace teras-hub-runner:1 sh c4/tests/test_render.sh
bash c4/tests/test_check_untouched.sh    # needs teras-c4; read-only on the network
bash c4/tests/test_render_live.sh        # needs teras-c4; read-only on the network
```

(In Git Bash, put `MSYS_NO_PATHCONV=1` in front of the `docker run` lines.)

## Exit codes

The same for every stage, `run.sh` and `pipeline.sh`:

| Code | Meaning |
|---|---|
| 0 | success / no changes |
| 1 | rejected, refused or failed (for example a bad intent at CHECK, or an intent RENDER cannot express) |
| 2 | could not run (bad usage, missing file, no image, Docker failure, a Python crash) |
| 3 | changes pending or drift (reserved for PLAN and DRIFT; CHECK and RENDER never return it) |

## CHECK (M1)

`check.sh` runs `c1/validate.py` and then `c1/semantic_check.py`, and stops at the first one that fails, printing
`CHECK FAILED at step 1/2 (YANG)` or `step 2/2 (semantic)` with C1's own messages. It reads only the intent file.
`tests/test_check.sh` runs every C1 bad file through it: each stops at its own step, with its own `# expect:` text or
rule id. `tests/test_check_untouched.sh` snapshots the live network (OVS fail mode and flows, `nft -s` table, VXLAN
devices, routes) before and after rejected runs, and the snapshots must be identical.

## RENDER (M2)

`render.py` runs the C1 gate again itself, so it never renders a rejected intent. It then writes three files into
`c4/build/` (atomically, sorted, with no timestamps, so the same intent always gives the same bytes):

| File | From the intent |
|---|---|
| `policy.env` | C3's 7 keys, in `c3/policy.env`'s format: `VTEP_A_IP`/`VTEP_B_IP` = the VTEP addresses, `ALLOWED_VNIS` = `access-policy/allowed-vni`, `IOT_BRIDGE` = the restricted tenant's `bridge`, `IOT_PORT_A`/`B` = its host's `vtep-port` on VTEP A/B, `IOT_ALLOWED_TCP_PORTS` = its TCP `allow` ports. ARP and ICMP get no key: C3 always allows them. |
| `apply.env` | `IMPLEMENTATION=openflow` or `nftables` from `access-policy/implementation` (default openflow), and `STATEFUL=1` or `0` from `access-policy/stateful` (default true). APPLY reads only files in `c4/build/`, never the intent. |
| `routes` | `<namespace> <destination> via <gateway> [metric <n>]`. On each VTEP: to the other VTEP's address /32, one route per path, via the path router's address on their link, with the path's metric. On each path router: to each VTEP /32 via that VTEP's address on their link. |

Rules RENDER enforces itself (design review 2026-12-06), refusing with exit 1 and writing nothing:

- VTEP "A" and "B" are the two VTEP names **sorted**, not their order in the list. Anything other than two VTEPs is refused.
- More than one restricted tenant is refused (policy.env has one set of `IOT_*` keys).
- The nft peer comes from `accept-vxlan-from`. More than one address is refused, and each VTEP must accept exactly
  the other VTEP's address. C3 writes the peer as the other VTEP's `*_IP`, so this check makes that equal to the intent.
- Exactly one link must join each VTEP and each path router. Routers that are not on a path get no routes.

Not rendered yet (M3): the desired state of the other C2-area objects (addresses, bridges, VXLAN, ports, MTU,
`ip_forward`) and the comparison-only `ovs-iot.flows` and `nft/<vtep>.c3_underlay.nft`. PLAN only compares with these
two; C3's `way2-openflow/apply.sh` still writes the flows and nft rules (ADR-008). If C3 adds a print-only mode, C4
switches to it and drops its copy (DESIGN.md §4).

How RENDER is tested against what C2 and C3 use today (read from their files, never changed):

- `policy.env` against `c3/policy.env`: the same keys, and the same values once the shell has read both files.
  C3's file has comments, so the bytes cannot be compared.
- `routes` against the 8 `ip -n NS route replace ...` lines in `c2/setup_underlay.sh` (58-61, 65-69), as sets,
  and against the live routes in `teras-c4` (`tests/test_render_live.sh`).
- Changed intents (paths swapped, TCP 23 added, a second restricted tenant): only the expected lines change, or
  RENDER refuses. `tests/test_render_rules.py` covers each refusal rule on intent data.

A live test of the rendered `policy.env` driving C3's `apply.sh` needs C3 to accept
`proposals/c3-policy-env-override.diff` first.

## Evidence

All evidence files are written by `bash c4/make_evidence.sh`. Every `$ ` line is the exact command that ran, followed by
its output and exit code. Each file also records the date, the commit, any uncommitted `c1`/`c4` files and the image ID.

| File | Shows |
|---|---|
| `evidence/runner-smoke.txt` | M0: bootstrap, container settings, 10 namespaces, C2 tests 28/30 (Way 2), 4 links HEALTHY, C3 7/7 |
| `evidence/runner-probes.txt` | M0: `nft -j -s`, `ovs-ofctl diff-flows` signs and stats, VXLAN changes in place, `ip -d -j` field names, `ethtool -k` text |
| `evidence/pipeline-bad-intent.txt` | M1: bad intents rejected at CHECK, live network unchanged |
| `evidence/pipeline-render.txt` | M2: rendered files, the RENDER tests, nothing written outside `c4/build/` |

## AI use

Claude Code (Anthropic) wrote the C4 M0-M2 scripts, tests, `make_evidence.sh` and the ADR-004 draft from DaoPhang's
plan and answers, and ran every test and evidence command in Docker on this machine. DaoPhang made the decisions
(ADR-004, design review 2026-12-06) and reviews the code.

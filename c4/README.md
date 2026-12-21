# Teras Hub — C4 A safe change pipeline

Owner: DaoPhang. Plan: [docs/plan/C1-C4-Task-Breakdown.md](../docs/plan/C1-C4-Task-Breakdown.md) (section 5).
Design: [DESIGN.md](DESIGN.md) (v4, final, updated for M3, M4, M6 and M10a; field-by-field mapping in [docs/render-mapping.md](docs/render-mapping.md),
diagram in [docs/diagram.md](docs/diagram.md)).
Decisions: [ADR-004](../docs/adr/ADR-004-c4-where-the-pipeline-runs.md) (where the pipeline runs and how it is started),
[ADR-008](../docs/adr/ADR-008-c4-who-writes-the-c3-area.md) (C4 writes the C2 area, C3's `apply.sh` writes the C3 area),
[ADR-009](../docs/adr/ADR-009-c4-drift-is-report-only.md) (DRIFT reports; a person runs `apply` to correct),
[ADR-012](../docs/adr/ADR-012-curveball-leaked-api-token.md) (curveball: the network API with short-lived, scoped,
audited tokens).

Every change to the network goes CHECK -> RENDER -> PLAN -> APPLY -> VERIFY, starting from the intent in
`c1/intent/teras-hub.yaml`. C4 reads the intent and the YANG module from `c1/`; it never keeps its own copy.
Done so far: **M0** (image and bootstrap), **M1** (CHECK), **M2** (RENDER), **M3** (PLAN, read-only), **M4** (APPLY,
VERIFY), **M6** (DRIFT, report only), **M7** (rebuild from a fresh clone, below), **M10a** (IPv6 for the tenant hosts,
below), and the **curveball** network API (below, ADR-012). Not built yet: the `test` stage, M10b (the IPv6 underlay).

## Layout

| Path | What | Status |
|---|---|---|
| `DESIGN.md`, `docs/` | the C4 design (v4) and its RENDER mapping and diagram | design |
| `runner/Dockerfile` | the pipeline image `teras-hub-runner:1`: every tool C2, C3 and C1 need, pinned | M0 |
| `bootstrap.sh` | host: build the image, (re)create the network container `teras-c4`, build the network (C2) and apply C3 Way 2 | M0 |
| `pipeline.sh` | host wrapper: committed-intent guard, then `run.sh <stage>`: check/render in a throwaway container, plan/apply/verify/drift in `teras-c4` (`docker exec`) | M0, M3, M4, M6 |
| `run.sh` | entry point inside the container: `check`, `render`, `plan`, `apply [--reviewed]`, `verify`, `drift` | M0-M4, M6 |
| `check.sh`, `check_support.py` | CHECK: `c1/validate.py` (YANG), `c1/semantic_check.py`, then `check_support.py` (only `openflow` is supported) | M1, M3 |
| `render.py` | RENDER: `build/policy.env`, `apply.env`, `routes` (M2); `desired-state.json`, `ovs-iot.flows`, `nft/<vtep>.c3_underlay.json` (M3) | M2, M3 |
| `plan.py`, `live.py` | PLAN: compare `c4/build/` with the live network (read-only commands only), print the plan with the exact write commands (M4), write `build/plan.json` | M3, M4 |
| `apply.py` | APPLY: the committed-intent guard; plan again; run exactly `plan.json`'s commands, then C3's script once; `--reviewed`; stop at the first failure | M4 |
| `verify.py` | VERIFY: C3's policy test, C2's topology and underlay tests, OVS fail mode / controller / vswitchd; M10a: the IPv6 DAD wait, `test_ipv6_tenants.sh`, `test_isolation.sh`; then PLAN last | M4, M10a |
| `ipv6.py` | the one text form for IPv6 addresses (Python `ipaddress`, compressed, lower case), used by RENDER and PLAN's live read | M10a |
| `drift.py` | DRIFT: the committed-intent guard, then PLAN's comparison under the header `DRIFT`; report only (no network write, no `plan.json`) | M6 |
| `demo_metric_change.sh` | the M4 demo: two real commits (r2 metric 200 -> 250, then its `git revert`), each through plan, apply, verify | M4 |
| `demo_leaked_token.sh` | the curveball incident replay: two dummy tokens "leak"; what each role could do; the audit lines; revocation through the intent (a "demo:" commit), CHECK catching the re-created problem; after 900 s, `git revert` of the revocation (a second commit) and the tokens refused as expired | curveball |
| `rebuild_from_clone.sh` | the M7 run: a fresh clone from GitHub, the README's rebuild steps with `CONTAINER=teras-c4-rebuild`, a no-cache image build as a probe; then removes that container and the clone | M7 |
| `api.py`, `api_auth.py`, `api_client.py`, `api.sh`, `.env.example` | curveball (ADR-012): the network API in `teras-c4` (127.0.0.1:8470), its token, role, approval and audit rules, the client, the host wrapper, and the template for `c4/.env` (the client secrets, never committed) | curveball |
| `lock.py` | the pipeline lock: `flock` on `build/.pipeline.lock`; `run.sh` holds it for each stage that writes `build/` (M4: and for APPLY, VERIFY; M6: DRIFT) | M3, M4, M6 |
| `constants.py` | values the pipeline needs that are not in the intent (`datapath_type`, OpenFlow 1.3, table names, C3's flow tables, the lock, APPLY's write order; M10a: `::1/128`, the IPv6 default prefix length, the DAD wait) | M2-M4, M10a |
| `tests/` | `test_check.sh`, `test_check_untouched.sh`, `test_render_rules.py`, `test_render.sh`, `test_render_live.sh` (M1-M2); `test_plan_rules.py`, `test_plan_live.sh`, `test_render_matches_c3.sh`, `test_plan_drift.sh`, `probe_nft_batch.sh`, `probe_nft_single_vni.sh` (M3); `test_apply_rules.py`, `test_apply_live.sh`, `probe_route_replace.sh`, `plan_fixture.py` (M4); `test_drift_rules.py`, `test_drift_live.sh` (M6); `test_ipv6_tenants.sh`, `test_isolation.sh`, `tenant_hosts.py` (M10a); `test_api_rules.py`, `test_api_live.sh`, case 18 of `test_plan_drift.sh` (curveball); `run_all.sh` (runs every C1 and C4 suite) | M1-M4, M6, M10a, curveball |
| `make_evidence.sh` | regenerates every file in `evidence/` except `pipeline-metric-change.txt` (the demo writes that) and `pipeline-rebuild.txt` (`rebuild_from_clone.sh` writes that), printing the exact commands | M0-M4, M6 |
| `proposals/` | diffs and notes for C2 and C3 (never applied by us; DaoPhang sends them) | not yet sent |
| `build/` | generated files (gitignored by the `build/` line in `.gitignore`) | |
| `evidence/` | real output only | per milestone |

## Rebuild from a fresh clone (M7)

**Current API credential setup (ADR-012):** Before running `bootstrap.sh`, generate local client credentials as shown in the root [README](../README.md) and save them in ignored `c4/.env`. After initial `pipeline.sh apply`, run `pipeline.sh approve`, `api.sh status`, `api.sh run viewer plan` and `api.sh run netops apply`. The final merged-branch test run passed **24/24 suites**, with 11 VERIFY checks, no drift, and 151 unchanged resources. The older M7 commands below describe the earlier pipeline-only workflow.

You need **Docker** (Docker Desktop on Windows, running) and **Git Bash** (from Git for Windows), or any bash with Docker
and Git. Nothing else is needed on the host: every tool the pipeline uses is in the pipeline image. The first
`bootstrap.sh` builds that image, which downloads Alpine packages (internet needed once). After that, nothing is downloaded.

```sh
git clone https://github.com/ChristineLeow04/teras-hub-network.git
cd teras-hub-network
bash c4/bootstrap.sh            # build the image, create teras-c4, build the network (C2), apply C3 Way 2
bash c4/pipeline.sh apply       # converge on the committed intent; expect "APPLY OK: 4 C2-area command(s) succeeded.", exit 0
                                #   (M10a: the 4 host IPv6 addresses; C2's scripts build IPv4 only)
bash c4/pipeline.sh verify      # expect VERIFY OK
bash c4/pipeline.sh drift       # expect "DRIFT: none", exit 0
bash c4/pipeline.sh apply       # run it again: still "nothing to apply" (running twice changes nothing)
```

- PR #10 integrated C1–C6 into `main` on 21 December 2026; cloning the default branch now retrieves the integrated version.
- If you already have a `teras-c4` from another clone, `bootstrap.sh` **replaces** it (it removes any container that
  carries its label). To keep it, give the new one another name: put `export CONTAINER=<name>` before the commands
  above (every script reads `CONTAINER`). A container without the label, such as a teammate's `teras-c2`, is never touched.
- Recorded run: `evidence/pipeline-rebuild.txt` (made by `bash c4/rebuild_from_clone.sh`, which follows exactly these
  steps in a new clone from GitHub, with `CONTAINER=teras-c4-rebuild`, then removes that container and the clone).

## How to run

From the repo root, in **Git Bash** (or any bash with Docker). The repo path contains spaces; the scripts quote it.

```sh
bash c4/bootstrap.sh                 # build the image, create teras-c4, build the network, apply C3 Way 2
bash c4/pipeline.sh check            # CHECK the intent (no network needed)
bash c4/pipeline.sh render           # CHECK, then RENDER into c4/build/
bash c4/pipeline.sh plan             # CHECK, RENDER, then PLAN against the live network in teras-c4 (read-only)
bash c4/pipeline.sh apply            # the guard, CHECK, RENDER, then APPLY: plans again and runs the plan's commands
bash c4/pipeline.sh apply --reviewed # the same, only if the plan equals the c4/build/plan.json you reviewed
bash c4/pipeline.sh verify           # CHECK, RENDER, then VERIFY: C2/C3 tests, OVS checks, IPv6 and isolation (M10a), PLAN last
bash c4/pipeline.sh drift            # the guard, CHECK, RENDER, then DRIFT: committed intent vs live network, report only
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
  `MISSING`. CHECK, RENDER, PLAN and VERIFY only report them (PLAN also records them in `plan.json`); APPLY and DRIFT
  refuse to run (exit 1, before CHECK) without them, when `INTENT_CLEAN` is not `yes`, or with any `INTENT` other than
  `c1/intent/teras-hub.yaml` (ADR-004, to be reviewed at M8).
- PLAN, APPLY, VERIFY and DRIFT run inside `teras-c4` (`docker exec`), because they read or change the live network there. If
  `teras-c4` is not running, `pipeline.sh` stops with exit 2 and says to run `bash c4/bootstrap.sh`.

Tests, all from the repo root. To run the 24 integrated C1/C4, API and live network test suites at once:

```sh
bash c4/tests/run_all.sh                 # needs teras-c4 and a committed c1/; one PASS/FAIL line per suite, then "RUN_ALL: PASS" (exit 0) or "RUN_ALL: FAIL" (exit 1)
```

It runs the C1 validation, C4 pipeline and API suites (not the separate probes or incident demo), then `pipeline.sh verify` and
`pipeline.sh drift`. Each suite passes only on exit 0. The full output goes to `c4/build/run_all.log`. It includes
`test_plan_drift.sh`, so it changes `teras-c4` by hand and undoes each change. Exit 2: the image or the container is
missing. Each suite on its own:

```sh
docker run --rm --network none -v "$(pwd -W):/workspace:ro" -w /workspace teras-hub-runner:1 sh c4/tests/test_check.sh
docker run --rm --network none -v "$(pwd -W):/workspace:ro" -w /workspace teras-hub-runner:1 python3 c4/tests/test_render_rules.py
docker run --rm --network none -v "$(pwd -W):/workspace:ro" -v "$(pwd -W)/c4/build:/workspace/c4/build" -w /workspace teras-hub-runner:1 sh c4/tests/test_render.sh
bash c4/tests/test_check_untouched.sh    # needs teras-c4; read-only on the network
bash c4/tests/test_render_live.sh        # needs teras-c4; read-only on the network
docker run --rm --network none -v "$(pwd -W):/workspace:ro" -w /workspace teras-hub-runner:1 python3 c4/tests/test_plan_rules.py
bash c4/tests/test_plan_live.sh          # needs teras-c4; read-only on the network
bash c4/tests/test_render_matches_c3.sh  # needs teras-c4; read-only on the network
bash c4/tests/test_plan_drift.sh         # needs teras-c4 and a committed c1/; CHANGES it by hand: drift reports each change, one apply undoes it
docker exec teras-c4 sh c4/tests/probe_nft_batch.sh    # M3 step 0 probes, in a throwaway namespace only
docker exec teras-c4 sh c4/tests/probe_nft_single_vni.sh   # one allowed VNI vs RENDER, throwaway namespace only
docker run --rm --network none -v "$(pwd -W):/workspace:ro" -w /workspace teras-hub-runner:1 python3 c4/tests/test_apply_rules.py
docker run --rm --privileged --network none -v "$(pwd -W):/workspace:ro" -w /workspace teras-hub-runner:1 sh c4/tests/probe_route_replace.sh
bash c4/tests/test_apply_live.sh         # needs teras-c4 and a committed c1/; writes nothing to the network
bash c4/demo_metric_change.sh            # MAKES TWO COMMITS (r2 metric 250, then git revert); writes its evidence file
docker run --rm --network none -v "$(pwd -W):/workspace:ro" -w /workspace teras-hub-runner:1 python3 c4/tests/test_drift_rules.py
bash c4/tests/test_drift_live.sh         # needs teras-c4 and a committed c1/; writes nothing to the network
docker exec -w /workspace teras-c4 sh c4/tests/test_ipv6_tenants.sh   # M10a: ping6 inside startup and inside research
docker exec -w /workspace teras-c4 sh c4/tests/test_isolation.sh      # M10a: who answers on the shared addresses (MAC), IPv4 + IPv6
```

(In Git Bash, put `MSYS_NO_PATHCONV=1` in front of the `docker run` lines.)

## Exit codes

The same for every stage, `run.sh` and `pipeline.sh`:

| Code | Meaning |
|---|---|
| 0 | success / no changes |
| 1 | rejected, refused or failed (for example a bad intent at CHECK, or an intent RENDER cannot express) |
| 2 | could not run (bad usage, missing file, no image, Docker failure, a Python crash) |
| 3 | changes pending or unexpected objects (PLAN), applied but unexpected objects remain (APPLY), drift found or unexpected objects (DRIFT); CHECK, RENDER and VERIFY never return it |

## CHECK (M1, step 3 at M3)

`check.sh` runs three steps and stops at the first one that fails, printing `CHECK FAILED at step N/3 (<name>)` with
that step's own messages: 1/3 `c1/validate.py` (YANG), 2/3 `c1/semantic_check.py`, 3/3 `c4/check_support.py` (M3: what
the pipeline supports; today only `access-policy/implementation: openflow`, C3 Way 2, until the lecturer answers, design
Q7). It reads only the intent file. `tests/test_check.sh` runs every C1 bad file through it: each stops at its own step,
with its own `# expect:` text or rule id; an `nftables` copy of the real intent stops at step 3/3.
`tests/test_check_untouched.sh` snapshots the live network (OVS fail mode and flows, `nft -s` table, VXLAN devices,
routes) before and after rejected runs, and the snapshots must be identical.

## RENDER (M2, M3)

`render.py` runs the C1 gate again itself, so it never renders a rejected intent. It then writes seven files into
`c4/build/` (atomically, sorted, with no timestamps, so the same intent always gives the same bytes):

| File | From the intent |
|---|---|
| `policy.env` | C3's 7 keys, in `c3/policy.env`'s format: `VTEP_A_IP`/`VTEP_B_IP` = the VTEP addresses, `ALLOWED_VNIS` = `access-policy/allowed-vni`, `IOT_BRIDGE` = the restricted tenant's `bridge`, `IOT_PORT_A`/`B` = its host's `vtep-port` on VTEP A/B, `IOT_ALLOWED_TCP_PORTS` = its TCP `allow` ports. ARP and ICMP get no key: C3 always allows them. |
| `apply.env` | `IMPLEMENTATION=openflow` or `nftables` from `access-policy/implementation` (default openflow), and `STATEFUL=1` or `0` from `access-policy/stateful` (default true). APPLY reads only files in `c4/build/`, never the intent. |
| `routes` | `<namespace> <destination> via <gateway> [metric <n>]`. On each VTEP: to the other VTEP's address /32, one route per path, via the path router's address on their link, with the path's metric. On each path router: to each VTEP /32 via that VTEP's address on their link. |
| `desired-state.json` (M3) | everything else PLAN compares: the namespaces; every interface with its kind, MTU, master and VXLAN `id`/`local`/`remote`/`port`; the addresses (including `127.0.0.1/8` on `lo` and the VTEP /32; M10a: `::1/128` on every `lo` and each host's `ipv6-address`/`ipv6-prefix-length`, default 64, in `ipv6.py`'s text form; building-iot has none in the intent); `ip_forward` on the path routers; and the C3 area's expected OVS bridge, fail mode `secure`, datapath `netdev`, no controller, ports, and TX checksum off on the IoT hosts. |
| `ovs-iot.flows` (M3) | **comparison only**: the flow table C3's `way2-openflow/apply.sh` writes from the same values (`STATEFUL=1`, TCP 554). |
| `nft/vtep-a.c3_underlay.json`, `nft/vtep-b.c3_underlay.json` (M3) | **comparison only**: the `inet c3_underlay` table C3's batch writes, as `nft -j -s list table` prints it, without `handle` fields. |

Rules RENDER enforces itself (design review 2026-12-06), refusing with exit 1 and writing nothing:

- VTEP "A" and "B" are the two VTEP names **sorted**, not their order in the list. Anything other than two VTEPs is refused.
- More than one restricted tenant is refused (policy.env has one set of `IOT_*` keys).
- The nft peer comes from `accept-vxlan-from`. More than one address is refused, and each VTEP must accept exactly
  the other VTEP's address. C3 writes the peer as the other VTEP's `*_IP`, so this check makes that equal to the intent.
- Exactly one link must join each VTEP and each path router. Routers that are not on a path get no routes.
- Exactly one OVS bridge, and it must carry the restricted tenant (M3; C3's `apply.sh` builds one bridge, `ovs-iot`).

The two comparison-only files are never applied: PLAN compares the live C3 area with them, and C3's
`way2-openflow/apply.sh` still writes the flows and nft rules (ADR-008). `tests/test_render_matches_c3.sh` shows that they
equal what C3's script wrote in `teras-c4`. If C3 adds a print-only mode, C4 switches to it and drops its copy
(DESIGN.md §4).

How RENDER is tested against what C2 and C3 use today (read from their files, never changed):

- `policy.env` against `c3/policy.env`: the same keys, and the same values once the shell has read both files.
  C3's file has comments, so the bytes cannot be compared.
- `routes` against the 8 `ip -n NS route replace ...` lines in `c2/setup_underlay.sh` (58-61, 65-69), as sets,
  and against the live routes in `teras-c4` (`tests/test_render_live.sh`).
- The seven files byte-identical on a second run; changed intents (paths swapped, TCP 23 added, a second restricted
  tenant): only the expected lines change, or RENDER refuses. `tests/test_render_rules.py` covers each refusal
  rule on intent data, and the M3 files.

C3 merged `proposals/c3-policy-env-override.diff` (2c179df, merged into `c1-c4` on 2026-12-12), so APPLY now passes
`POLICY_ENV=/workspace/c4/build/policy.env` to C3's `apply.sh` (`C3_POLICY_ENV_SUPPORTED = True`).

## PLAN (M3)

`bash c4/pipeline.sh plan` runs `sh c4/run.sh plan` inside `teras-c4`: CHECK, RENDER, then `plan.py`, which compares
`c4/build/` with the live network and changes nothing. It runs only the read-only commands on `live.py`'s list (`ip
netns list`, `ip -n NS -d -j link show`, `-4 -j addr show`, `-j route show`, `sysctl -n`, `nft -j list tables`,
`nft -j -s list table`, `ovs-appctl ... version`, `ovs-vsctl` list/get commands, `ovs-ofctl diff-flows`, `ethtool -k`);
anything else raises an error. `python3 c4/plan.py c4/build --show-commands` prints every command it ran.

- RENDER and PLAN hold the pipeline lock (`c4/lock.py`: `flock` on `c4/build/.pipeline.lock`, seen by `teras-c4` and the
  throwaway RENDER container alike); `run.sh` holds it for the whole stage. Busy: wait up to 10 s, then exit 2.
- Output, one line per difference: `+ create`, `~ update`, `- delete`, `! unexpected`, then `= N resources unchanged`
  and `Plan: N to create, N to update, N to delete, N unexpected.` C3-area lines end in `[C3 area]` (APPLY calls
  C3's `apply.sh` once for those). M4: under each C2-area line, its exact write commands (`      $ ip -n ...`), and
  the C3 call when one is needed. On the network bootstrap built: 120 resources unchanged, 0 of everything, exit 0.
  M10a: 134 resources; on a freshly bootstrapped network the first PLAN shows the 4 host IPv6 addresses as `+ create`.
- Deleted only if owned by name: routes to a VTEP /32 in the VTEPs and routers, addresses on the interfaces the intent
  names (on `lo`, C4 owns only `127.0.0.1/8`, `::1/128` (M10a) and the VTEP /32: missing ones are created, others are
  unexpected), and in
  the C3 area the extra flows,
  extra rules in chain `input` and the Way 1 `netdev c3_iot` table (C3's script removes those). Everything else that
  is not in the intent (extra devices, addresses on other interfaces, chains, OVS ports, tables, namespaces) is
  `! unexpected`: reported,
  never deleted.
- Refusals (exit 1): `needs rebuild` (a namespace, veth or host interface is missing or of another kind, or a
  planned bridge or VXLAN create looks like a rename of an unexpected device: same member ports or same VNI); `not
  supported by C3's apply.sh; needs a C3 change` (vxlan-dstport, OVS bridge name, IoT VXLAN interface or host names);
  `policy change needs c3-policy-env-override.diff (C3)` (only while `C3_POLICY_ENV_SUPPORTED` is `False`: a C3-area
  change and the rendered values differ from `c3/policy.env`; it is `True` since C3 merged the diff); `implementation nftables not supported`. PLAN prints the plan, then
  every reason, and writes no `plan.json` (an old one is removed).
- Otherwise it writes `c4/build/plan.json` (intent, commit, `intent_clean`, SHA-256 of every rendered file, the actions,
  the unexpected objects, and whether APPLY must call C3's script; M4: `writes`, every C2 command in write order, and
  `c3_call`), for `apply --reviewed`. Exit 0 when there is nothing to do, 3 when there are changes or unexpected
  objects.

Tests: `tests/test_plan_rules.py` (the comparison on data, no network: each kind of difference and each refusal);
`tests/test_plan_live.sh` (on `teras-c4`, read-only: the real intent, changed intents rendered into
`c4/build/test-plan/`, the lock, no container, and the live state identical before and after);
`tests/test_plan_drift.sh` (the hand changes of plan §5.8, each undone; the only thing allowed to change `teras-c4` by
hand, see CLAUDE.md); `tests/probe_nft_batch.sh` (M3 step 0: an `nft -f` batch is all-or-nothing, and `flush table`
keeps an extra chain, emptied; in a throwaway namespace only).

Found at M3 (DESIGN.md §8): `ovs-vsctl set-fail-mode ovs-iot standalone` makes OVS replace C3's 8 flows with its own
`priority=0 actions=NORMAL`, and setting `secure` again does not bring them back. So that hand change shows as 10 plan
lines (fail mode, 8 missing flows, 1 extra flow). The test undoes it with C3's `STATEFUL=1 sh c3/way2-openflow/apply.sh`
and requires an empty PLAN; `bash c4/bootstrap.sh` is the fallback only if PLAN is not empty then. (M4: one `apply`
undoes it; see below.)

## APPLY and VERIFY (M4)

`bash c4/pipeline.sh apply` runs `sh c4/run.sh apply` inside `teras-c4`, under the lock: the committed-intent guard,
CHECK, RENDER, then `apply.py`. APPLY plans again with PLAN's own code and runs **exactly** the commands in the plan
(`plan.json` `writes`, in write order: sysctl, bridges, VXLANs, links, address creates, address deletes, route creates,
route updates, route deletes), then C3's `STATEFUL=<apply.env> sh c3/way2-openflow/apply.sh` once if the plan has a
C3-area change. It derives nothing itself.

- `apply --reviewed`: refuses (exit 1) unless the new plan equals the saved `c4/build/plan.json` from `plan`.
- Nothing to do: `APPLY: nothing to apply (no write command run).`, exit 0; C3's script is not called.
- The first failed command stops it: it prints what was applied, what failed (command, exit, stderr) and what was not
  applied, and exits 1. No rollback: fix the cause and run `apply` again. (Tested with a fake runner only; a live failure
  test is still missing, DESIGN.md §6.5.)
- Unexpected objects are never touched: APPLY exits 3 and VERIFY fails until they are removed by hand.
- At the end: `plan.json` removed, the output in `c4/build/apply.log`, and `next: bash c4/pipeline.sh verify`.
- Rollback = `git revert <commit>` then `bash c4/pipeline.sh apply` (tested by `demo_metric_change.sh`).

`bash c4/pipeline.sh verify` runs C3's `test_policy.sh` (7/0), C2's `test_topology.sh` with `IOT_BRIDGE_EXPECTED=ovs-iot`
(30/0; before C2 merged that parameter on 2026-12-12 it was 28/30, with the two Way 2 failures as KNOWN-FAIL), C2's `check_underlay_health.sh` (4 HEALTHY), fail mode `secure`, no controller, and
`ovs-vswitchd` answering on both VTEPs; M10a: waits until no IPv6 address is `tentative` (at most 10 s; no `nodad`,
so APPLY's IPv6 addresses go through duplicate address detection, about 2 s), then `tests/test_ipv6_tenants.sh` (ping6
inside startup and inside research, 4/0) and `tests/test_isolation.sh` (8/0); then PLAN last (must be empty). Exit 0
pass, 1 fail.

`tests/test_isolation.sh` (M10a): startup and research use the same addresses, so a ping that works proves nothing.
For each shared address (IPv4 and IPv6, both directions), it runs tcpdump on the sender's interface while pinging and
passes only if every echo reply came from the own tenant's host, by source MAC (and that MAC differs from the twin's in
the other tenant). Before M10a no test showed this isolation, not even for IPv4.

IPv6 at M10a is tenant-only (DESIGN.md §14): host addresses and `::1`. PLAN reads IPv6 addresses (`ip -6 -j addr show`,
`fe80::` skipped) but no IPv6 routes, so a hand-added IPv6 route is not detected yet (M10b).

Tests: `tests/test_apply_rules.py` (fake runner, no network: the guard, the commands in order, stop at the first failure,
the policy check, `--reviewed`); `tests/test_apply_live.sh` (two applies on the converged network change nothing,
`--reviewed`, the guard; writes nothing to the network); `tests/probe_route_replace.sh` (what `ip route replace`
replaces, in a throwaway container); `tests/test_plan_drift.sh` (each hand change undone by one `apply`, then PLAN empty
and VERIFY; case 5, an extra nft chain, is never deleted by APPLY: the test checks that, then removes it as cleanup;
M6: cases 6-14 run the bridge, VXLAN (create and re-create), address (create and delete), MTU, link up, master and
`ip_forward` commands live; M10a: cases 15-16, a host IPv6 address removed and an extra IPv6 address, each followed by a
second apply that must have nothing to apply; case 17, VERIFY's DAD wait live: an extra IPv6 address, then the wait
straight away, which must wait > 0 s and pass; one apply deletes the address);
`demo_metric_change.sh` (r2 200 -> 250 and back with `git revert`, real commits).

## DRIFT (M6)

`bash c4/pipeline.sh drift` runs `sh c4/run.sh drift` inside `teras-c4`, under the lock: the committed-intent guard
(the same as APPLY's: drift is measured against the committed intent only), CHECK, RENDER, then `drift.py`, which runs
PLAN's comparison and prints it under the header `-- DRIFT:` / `DRIFT  intent <file> @ <commit>`: every difference with
the commands `apply` would run, and every unexpected object. **Report only**: it writes nothing to the network and no
`plan.json` (a plan saved for `apply --reviewed` is left as it is). To correct drift, run `bash c4/pipeline.sh apply`
(design Q22, ADR-009); unexpected objects are never deleted by the pipeline and must be removed by hand (P1). Its counts
line says `Drift: N to create, ...` (PLAN's says `Plan: ...`).

- No drift: `DRIFT: none. ... (exit 0)`.
- Drift or unexpected objects: `DRIFT FOUND (exit 3): N difference(s) from the committed intent, M unexpected object(s).`
- Refused (exit 1): the guard, CHECK, or a PLAN refusal. Could not run (exit 2): no container, lock busy, a read failed.

Tests: `tests/test_drift_rules.py` (no network, a fake comparison: the guard, every exit code, the report, no
`plan.json`); `tests/test_drift_live.sh` (no drift, a saved `plan.json` kept, the guard, no container, lock busy; writes
nothing to the network); `tests/test_plan_drift.sh` (each hand change reported by `drift`, then one `apply`).

## Network API (curveball: a leaked API token, ADR-012)

A minimal API in `teras-c4` (Python standard library, `c4/api.py`) runs the pipeline stages for callers that hold a
token. It listens on 127.0.0.1:8470 inside the container only (`--network none`, ADR-004). DaoPhang's decisions
(2026-12-18) and the options compared are in ADR-012.

```sh
cp c4/.env.example c4/.env          # then put a long random secret in each line (never commit c4/.env)
bash c4/api.sh start                # bootstrap.sh does this too; the API reads its settings on every request
bash c4/pipeline.sh apply           # installs the API settings from the intent (PLAN: "+ create api-settings")
bash c4/pipeline.sh approve         # host only: approve the committed intent for APPLY and DRIFT through the API
bash c4/api.sh run viewer plan      # log in as viewer, then GET /api/v1/plan
bash c4/api.sh run netops apply     # log in as netops, then POST /api/v1/apply (the approved commit only)
bash c4/api.sh token TOKEN plan     # call with a given token (the incident replay); bash c4/api.sh audit 20
```

- **Settings come from the intent** (`api` in `c1/intent/teras-hub.yaml`): `token-lifetime` 900 s (YANG allows 60 to
  3600), the clients with their role and the NAME of the variable holding their secret, and `revoked-token`. RENDER
  writes `build/api-settings.json`; PLAN compares it with `build/api/settings.json` and shows `+ create` / `~ update
  api-settings` with one command (`install -D ...`, write step 10); APPLY installs it; DRIFT reports a hand edit; VERIFY
  check 10 asks the running API for the hash of the settings it serves and checks a wrong secret gets 401.
- **Tokens**: `POST /api/v1/auth/token` with a client and its secret gives `<12-hex ID>.<secret part>`, valid for
  `token-lifetime`. Refused (401): expired, revoked (ID in `revoked-token`), client no longer in the intent, unknown,
  forged or malformed. The role is read from the intent at each request: `viewer` may run plan, verify, drift;
  `netops` also apply (403 otherwise). `build/api/tokens.json` holds only the SHA-256 of each secret part.
- **Committed intent only**: the API runs APPLY and DRIFT with `COMMIT=<approved commit>` and `INTENT_CLEAN=yes` only
  while `c1/intent` and `c1/yang` on disk are exactly what `bash c4/pipeline.sh approve` copied from HEAD
  (`build/approved/`); otherwise 409. A request body is never applied.
- **Audit**: every request is one JSON line in `build/api/audit.log`: time, method, path, HTTP status, token ID,
  client, role, the stage's exit code, the approved commit and the reason. Never a token or a secret.
- **Revoking a token**: add its ID (from the audit log) to `api/revoked-token`, commit, `approve`, `apply`, `verify`.
- Answers: 200 (stage exit 0 or 3), 409 (stage exit 1, or no approved intent), 503 (exit 2, e.g. lock busy;
  `Retry-After: 10`), 401, 403, 404, 405, 400. `bash c4/api.sh` and `c4/api_client.py` exit 0, 3, 1 or 2 the same way.

Tests: `tests/test_api_rules.py` (no network, a fake clock: login, expiry, revocation, roles, approval, PLAN's
`api-settings` actions, the stage environment without secrets); `tests/test_api_live.sh` (the running API: health,
401 for a wrong secret, a viewer plan, 403 for a viewer apply, 401 for missing, malformed and forged tokens, 409 without
approval, a netops apply and drift, no secret in the audit log, token store or process list);
`tests/test_plan_drift.sh` case 18 (the token lifetime raised to 3 days by hand in the running API's settings: DRIFT
reports it, one apply puts it back).

## Evidence

All evidence files are written by `bash c4/make_evidence.sh`, except `pipeline-metric-change.txt` (written by
`bash c4/demo_metric_change.sh`, because the demo makes commits), `curveball-leaked-token.txt` (written by
`bash c4/demo_leaked_token.sh`, which makes commits too) and `pipeline-rebuild.txt` (written by
`bash c4/rebuild_from_clone.sh`, because it needs the pushed commit on GitHub). Every `$ ` line is the exact command that ran, followed by
its output and exit code. Each file also records the date, the commit, any uncommitted `c1`/`c4` files and the image ID.

| File | Shows |
|---|---|
| `evidence/runner-smoke.txt` | M0: bootstrap, container settings, 10 namespaces, C2 tests (30/30 with `IOT_BRIDGE_EXPECTED=ovs-iot` since the merge of 2026-12-12; 28/30 before), 4 links HEALTHY, C3 7/7; M10a: one apply (the 4 host IPv6 addresses) |
| `evidence/runner-probes.txt` | M0: `nft -j -s`, `ovs-ofctl diff-flows` signs and stats, VXLAN changes in place, `ip -d -j` field names, `ethtool -k` text |
| `evidence/plan-inventory.txt` | M3 step 0: read-only inventory of every namespace and the C3 area; `ip route show PREFIX` is an exact match; `nft -f` batch all-or-nothing, `flush table` keeping an extra chain, and how nft lists one allowed VNI (throwaway namespace) |
| `evidence/pipeline-bad-intent.txt` | M1 (step 3 at M3): bad intents rejected at CHECK, live network unchanged |
| `evidence/pipeline-render.txt` | M2-M3: the seven rendered files, the RENDER tests, nothing written outside `c4/build/` |
| `evidence/render-matches-c3.txt` | M3: the comparison-only flows and nft JSON equal what C3's script wrote, on both VTEPs |
| `evidence/pipeline-plan.txt` | M3-M4: PLAN on the bootstrap network (0 changes), `plan.json`, the PLAN unit tests (incl. the write commands), PLAN on changed intents, lock, live state unchanged |
| `evidence/pipeline-apply.txt` | M4: the APPLY rules (fake runner), the route replace probe, two applies that change nothing, `--reviewed`, the guard, live state unchanged |
| `evidence/pipeline-verify.txt` | M4: VERIFY on the bootstrap network (6 PASS, 1 KNOWN-FAIL); M10a: 9 PASS, 1 KNOWN-FAIL, incl. the DAD wait, ping6 in each tenant and isolation by MAC; after the merge of `team-c2-c3-integration`: 10 PASS, 0 KNOWN-FAIL |
| `evidence/pipeline-drift.txt` | M6: DRIFT on the bootstrap network (no drift, no `plan.json`), the DRIFT rules (fake comparison), the live refusals, live state unchanged |
| `evidence/pipeline-rebuild.txt` | M7 (not re-run at M10a: it clones the pushed commit, and M10a is not pushed), written by `rebuild_from_clone.sh`: a fresh clone from GitHub, the README's rebuild steps (bootstrap, apply, verify, drift, apply again), the clone unchanged; a no-cache image build as a probe |
| `evidence/plan-hand-changes.txt` | M3-M6, M10a: 16 hand changes (plan §5.8, plus bridge, VXLAN, address, MTU, `ip_forward`, link up, master, VXLAN re-create; M10a: IPv6 address removed, extra IPv6 address), each reported by `drift` and undone by one `apply` (every write command it ran), PLAN empty and VERIFY after each; case 5 left by apply as designed, then cleaned up |
| `evidence/pipeline-metric-change.txt` | M4, written by `demo_metric_change.sh`: r2 200 -> 250 through plan, `apply --reviewed`, verify, a second apply; then `git revert`, apply, verify, a second apply |
| `evidence/curveball-leaked-token.txt` | curveball (ADR-012), written by `demo_leaked_token.sh`: two leaked dummy tokens (IDs only): viewer read 200 and change 403; netops read 200, change 200 only for the approved commit, 409 for an unapproved edit; their audit lines; DRIFT none; revocation through the intent (commit `4f16262`) and 401 "token revoked", a new token still works; CHECK rejecting a 3-day lifetime and a secret in the intent; after 900 s, `git revert` (commit `b5beea4`) and 401 "token expired"; PLAN empty, DRIFT none |

## AI use

Claude Code (Anthropic) wrote the C4 M0-M4, M6, M7 and M10a scripts, tests, `make_evidence.sh`, `demo_metric_change.sh`,
`rebuild_from_clone.sh`, `tests/run_all.sh`, the ADR-004, ADR-008 and ADR-009 drafts, `proposals/root-readme-rebuild.md` and the M3-M7
and M10a updates to DESIGN.md from DaoPhang's plan and answers, and ran every test, the
demo (its two "demo:" commits) and every evidence command in Docker on this machine.
For the curveball (leaked API token), Claude Code wrote the network API (`api.py`, `api_auth.py`, `api_client.py`,
`api.sh`, `.env.example`), its integration in RENDER, PLAN, APPLY, VERIFY, `pipeline.sh approve` and `bootstrap.sh`,
the tests (`test_api_rules.py`, `test_api_live.sh`, `test_plan_drift.sh` case 18) and the ADR-012 draft, and ran the
tests in Docker on this machine.
DaoPhang made the decisions (ADR-004, ADR-008, design review 2026-12-06, the M3 answers, the IPv6 answers of
2026-12-12, the curveball answers of 2026-12-18) and reviews the code.

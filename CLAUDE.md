# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project

WIC2005 group mini-project: operate a programmable network for the client **Teras Hub**
([brief](https://firdaussahran.github.io/wic2005/mini-project/)). The network is emulated with Linux
network namespaces inside one privileged Docker container (`teras-c2`). Address block `10.62.0.0/16`.

| Part | Brief title | Folder | Owner / status |
|---|---|---|---|
| C1 | Intent with a schema | `c1/` | DaoPhang (see C1 + C4 section); M0-M5, M9a and the curveball API settings built; on `main` since PR #10 (2026-12-21) |
| C2 | Underlay and tenants | `c2/` | teammate; built |
| C3 | One job, two ways | `c3/` | teammate; built (access control; Way 2 chosen) |
| C4 | A safe change pipeline | `c4/` | DaoPhang; M0-M4, M6, M7, M10a built (bootstrap, CHECK, RENDER, PLAN, APPLY, VERIFY, DRIFT, rebuild from a fresh clone, IPv6 tenant-only) and the curveball network API (ADR-012); on `main` since PR #10 (2026-12-21); `test` stage not started (`c4/tests/run_all.sh` runs every suite) |
| C5 | Monitoring and one automatic fix | `c5/` | teammate; built; on `main` |
| C6 | Security | `c6/` | teammate; built; on `main` |

Each component owns its folder (`README.md`, scripts, `tests/`, `evidence/`). ADRs live in `docs/adr/`.
The root `README.md` has the rebuild steps, team table, group agreement and AI use. `c2/` and `c3/` are read-only for Claude Code (see Group rules).

## Architecture (what you need several files to see)

- **Topology** (`c2/setup_underlay.sh`, `c2/setup_overlays.sh`): 10 namespaces. `vtep-a` (lo `10.62.255.1/32`)
  and `vtep-b` (lo `10.62.255.2/32`) connect through `r1` (primary, route metric 100) and `r2` (backup,
  metric 200) over four /30 veth links (`10.62.0.0/30`, `.4/30`, `.8/30`, `.12/30`; VTEP-side ifaces
  `a-r1 b-r1 a-r2 b-r2`, router-side `r1-a r1-b r2-a r2-b`). Both metrics are installed at once;
  failover today is manual.
- **Tenants**: VXLAN on UDP 4789, MTU 1450. One Linux bridge plus one VXLAN interface per tenant on each VTEP.
  startup VNI 1001 (`br-st`, `vx-st`), research VNI 1002 (`br-rs`, `vx-rs`), building-iot VNI 1003 (`br-iot`, `vx-iot`).
  startup and research **both** use `10.62.10.11/24` and `.12/24` on purpose. IoT uses `10.62.30.11/.12`.
  VTEP host ports are `va-*0` and `vb-*0`; the host-side ifaces are `st-a0`, `rs-a0`, `iot-a0`, etc.
- **Access control** (`c3/`): every C3 script sources `c3/policy.env` (resolved as `$HERE/../policy.env`).
  The VTEP-peer and VNI rules are nftables table `inet c3_underlay` on each VTEP in **both** ways.
  Way 2 (chosen, ADR-003) moves the IoT ports and `vx-iot` from `br-iot` into OVS bridge `ovs-iot`.
  There is one OVS instance per VTEP: `OVS_RUNDIR=/var/run/c3-ovs/<vtep>`, userspace datapath, `-O OpenFlow13`.
  `fail-mode` must stay `secure`: standalone with no controller ignores the flows. `STATEFUL=1` adds conntrack,
  and only that blocks the source-port-554 attack.
- **C2's scripts are bootstrap scripts**, not the C4 pipeline (`c2/INTEGRATION.md`). C4 is meant to become
  the only automated writer of route changes (INTEGRATION.md §4–5).

## Running things (inside `teras-c2`)

Network commands run **inside the container**, never on the Windows host. From PowerShell, in the repo root:

```powershell
docker run -dit --name teras-c2 --privileged --network bridge -v "${PWD}:/workspace" -w /workspace alpine:3.20 sh
docker exec -it teras-c2 sh          # if it already exists: docker start teras-c2 first
```

```sh
apk add --no-cache iproute2 iputils tcpdump bash nftables openvswitch ethtool   # C2 + C3
apk add --no-cache iperf3 coreutils netcat-openbsd    # only for c3/measure and c3/tests/attack_sport554.sh
sh c2/setup_underlay.sh && sh c2/setup_overlays.sh    # build; expect 10 namespaces (ip netns list)
sh c2/tests/test_topology.sh                          # expect PASS 30 (28 while Way 2 is applied; with Way 2 run
                                                      #   IOT_BRIDGE_EXPECTED=ovs-iot sh c2/tests/test_topology.sh -> 30)
sh c2/tests/check_underlay_health.sh                  # read-only; 4 links HEALTHY
STATEFUL=1 sh c3/way2-openflow/apply.sh               # apply C3 Way 2 (the chosen implementation)
sh c3/tests/test_policy.sh                            # expect PASS 7, FAIL 0
sh c3/way2-openflow/remove.sh                         # cleanup: remove Way 2 (also removes Way 1 tables)
sh c2/cleanup_topology.sh                             # cleanup: delete all 10 namespaces
```

- C4 pipeline: `bash c4/pipeline.sh <stage>` (container `teras-c4`). Run from Git Bash on the host, not inside
  `teras-c2`; `bash c4/bootstrap.sh` creates `teras-c4`. Teammates keep using `teras-c2` for C2/C3.
- Each test script is one suite with no per-test selector. To check one thing, run its command from the script.
- Way 2 makes 2 C2 checks fail on purpose: "`va-iot0`/`vb-iot0` belongs to `br-iot`", unless the test is told the
  bridge: `IOT_BRIDGE_EXPECTED=ovs-iot` (C2, 8681445). C4's VERIFY passes it, so VERIFY has no KNOWN-FAIL any more.
- `c3/tests/test_policy.sh` is **not read-only**: it briefly creates `rogue` (in r2) and `badvni` (in vtep-a)
  VXLAN devices, then deletes them. `apply.sh` re-runs Way 1, which flushes `c3_underlay` and resets its counters.
- Namespace state does not survive a container restart. Do not run cleanup while someone else is using the topology.

## Environment

- Windows with Docker Desktop. Don't assume `make`, Python or Linux tools exist on the host. WSL (Ubuntu) may be
  used for convenience (git, make), but **the pipeline runs only in Docker**. Never depend on WSL in scripts or the README.
- Pipeline image (decided): `c4/runner/Dockerfile`, `FROM alpine:3.20`, with pinned versions of everything C2 and C3
  install plus python3, py3-yaml, libyang (`yanglint`) and pyang. The pipeline's container `teras-c4` (`CONTAINER=` to
  override) is created from it by `c4/bootstrap.sh`, which labels it and never removes a container without that label.
  No Docker socket mounting.
- The repo path contains spaces, so always quote it (`"${PWD}"`, `"$(pwd)"`). In Git Bash, `docker -v` needs
  `MSYS_NO_PATHCONV=1` and `$(pwd -W)`.
- `.gitattributes` forces LF for `*.sh *.env *.py *.yang *.yaml` etc. CRLF breaks them in the container
  (`set: illegal option -`). After pulling it into an old Windows clone, run once on a clean tree:
  `git rm --cached -r -q . && git reset --hard`. A person runs this, not Claude Code: it rewrites files in `c2/` and `c3/`.

## Group rules

- **`c2/` and `c3/` are read-only. NEVER edit, create, delete, move or rename any file in `c2/` or `c3/`, for any
  reason, even with approval in a chat message. No exceptions.** Running their scripts and reading their files is
  allowed. No script, pipeline stage or command may write output into `c2/` or `c3/` (RENDER writes only to
  `c4/build/` and never overwrites `c3/policy.env`). Changes needed from C2 or C3 are kept as diffs in
  `c4/proposals/`; DaoPhang sends them, and their owners apply them.
- **Git and `c2/`/`c3/`:** Claude Code may run `git pull` and `git merge main`, which bring in the owners' own changes
  to `c2/` and `c3/`. If a pull or merge gives a conflict in `c2/` or `c3/`, stop and ask DaoPhang; never resolve it.
  Never commit any change to `c2/`, `c3/`, `c5/` or `c6/` other than what comes from `main` or from a teammate branch
  DaoPhang explicitly tells me to merge; their files must arrive unchanged.
- **No secrets.** No passwords, tokens or keys in any file or commit. Read credentials from environment
  variables, provide a `.env.example`, and never commit `.env`.
- **Evidence is real.** Files in any `evidence/` folder come from real runs on our network. Never invent,
  edit or "tidy" output.
- **Never run evidence while another Claude Code session is open** (`make_evidence.sh`, `rebuild_from_clone.sh`,
  `demo_metric_change.sh`, C1's `make_evidence.sh`). On 2026-12-12 a second session started during an evidence run and
  its scratch folder `%TEMP%\claude\s\...` vanished with the run's terminal log (the evidence files were not hit).
- **ADRs** go in `docs/adr/`, numbered by component: ADR-001 C1, 002 C2, 003 C3, 004 C4, 005 C5, 006 C6, and
  ADR-007 onwards for extras. Each needs at least two real options, evidence, cost, and what would make us
  change it. Write each one when the decision is made and commit it with the change.
- Make small commits with clear messages. Merge to `main` through pull requests. Never commit `c4/build/` or `.env`.
- Record AI-assisted work in the README "AI use" section (which tool, what it did).

## C1 + C4 (owner: DaoPhang; plan: [docs/plan/C1-C4-Task-Breakdown.md](docs/plan/C1-C4-Task-Breakdown.md))

Read the plan, including "Folder and working rules" in section 1. If the code and the plan disagree, trust
the code and tell the owner.

**Folder rule**
- Create two folders, c1/ and c4/, matching the existing c2/ and c3/ layout (see section 9 of my plan).
- All C1 work goes inside c1/: intent file, YANG module (+ old/ revisions), validate.py, semantic_check.py, schema tests, c1/README.md, c1/evidence/.
- All C4 work goes inside c4/: pipeline stages (check, render, plan, apply, verify, drift), runner/container files, pipeline tests, c4/README.md, c4/evidence/. Generated files go in c4/build/ (gitignored).
- C4 reads the intent and YANG from c1/; it never keeps its own copy.
- Outside c1/ and c4/, only touch: CLAUDE.md, docs/adr/ (my ADRs), and the root README (only my sections). Anything else needs my approval first. (c2/ and c3/ are never touched, not even with approval: see Rules.)

**Subagents**
- You may create as many subagents as you want and give each one a task from my plan. Keep C1 tasks in c1/ and C4 tasks in c4/.
- Every subagent must report back what it did: files created or changed, commands run, results (pass/fail with the real output), and anything left unfinished. Pass every report on to me. Don't hide or merge away problems.
- NO ASSUMPTIONS. If a subagent, or you, is unsure about anything (a value, a name, a design choice, which option to pick, whether something is in scope), it must stop that part and ask. Subagents send their questions to you, and you MUST bring them to me word for word and wait for my answer. Do not answer them yourself, do not guess, and do not pick a default to keep going.
- Subagents follow every rule in CLAUDE.md, including: NEVER edit, create, delete, move or rename any file in c2/ or c3/, for any reason, even with approval in a chat message (no exceptions; running their scripts and reading their files is allowed), no secrets, and evidence only from real runs.

**Rules**
- `c1/intent/teras-hub.yaml` will be the single source of truth. Never change the live network by hand.
  Every change goes check -> render -> plan -> apply -> verify.
- `c4/tests/test_plan_drift.sh` is the only thing allowed to change `teras-c4` by hand, and it undoes every change.
- NEVER edit, create, delete, move or rename any file in `c2/` or `c3/`, for any reason, even with DaoPhang's
  approval in a chat message. No exceptions. Running their scripts and reading their files is allowed.
  The pipeline never writes there either: RENDER writes only to `c4/build/` (never overwrite `c3/policy.env`),
  and no script saves output in `c2/` or `c3/`. Changes needed from C2 or C3 stay as diffs in `c4/proposals/`
  for DaoPhang to send; their owners apply them.
- The YANG module must pass `pyang --strict`. Each `c1/tests/bad-*.yaml` must fail for the rule it targets.
  Read the error message, not just the exit code: a broken leafref can reject a file for the wrong reason.
  `run_tests.sh` matches our own YANG `error-message` text (or the rule name/path), never libyang's wording, so the
  tests pass on libyang 2 and 3. Evidence comes from the yanglint in the pipeline image (libyang 2.1.148).
- Schema changes: "released" means merged to `main` (pushing `c1-c4` did not count). It was merged on 2026-12-21 (PR #10, revision 2026-12-12), so the next rule applies. Before that,
  we edited the current unreleased revision in place (YANG allows only one revision per date) and updated its
  description; a new revision was optional, for when we want `schema-update` evidence. From the merge to `main`
  onwards, every schema change copies the module to `c1/yang/old/`, adds a new dated `revision`, runs
  `pyang --check-update-from` (in the pipeline image add `-P /usr/share/yang/modules/libyang` so it finds
  `ietf-inet-types`), and gets a heads-up to the group.
- Ask the owner before deciding anything listed as a blocker in section 3 of the plan.
- Quote YAML values that PyYAML could mistype (IP addresses, `NO`, `010`, `1.10`).

## IPv6 dual-stack (DaoPhang's decisions, 2026-12-12)

Block `fd00:4962::/32` (group table: `docs/design.md` §11 on branch `rechecking-latest-design`). IPv4 stays as it is.

| Object | IPv4 | IPv6 | Half |
|---|---|---|---|
| startup and research hosts (shared on purpose) | `10.62.10.11/24`, `.12/24` | `fd00:4962:10::11/64`, `::12/64` | a |
| building-iot hosts | `10.62.30.11/24`, `.12/24` | `fd00:4962:30::11/64`, `::12/64` (schema only, see below) | a |
| `lo` in every namespace (kernel-made) | `127.0.0.1/8` | `::1/128` | a |
| VTEP loopbacks | `10.62.255.1/32`, `.2/32` | `fd00:4962:ff::1/128`, `::2/128` | b |
| links vtep-a-r1, vtep-b-r1, vtep-a-r2, vtep-b-r2 | `10.62.0.0/30` ... `.12/30` | `fd00:4962:0:1::/64` ... `fd00:4962:0:4::/64` (lower IPv4 end = `::1`, higher = `::2`) | b |
| VTEP and router routes | metric 100 (r1) / 200 (r2) to the /32s | the same metrics, to the /128s | b |
| router forwarding | `net.ipv4.ip_forward=1` | `net.ipv6.conf.all.forwarding=1` | b |

- **VXLAN tunnels stay on IPv4** (huiminn7 records it in ADR-011). `accept-vxlan-from` and C3's `ip saddr` rule stay IPv4.
- **building-iot:** the schema supports IoT IPv6, but the intent gives building-iot no IPv6 until C3's flows allow
  ND. C3's OVS flows drop all IPv6, including ND. Do NOT draft a C3 diff: row 5c of the group's IPv6 task
  table is C3's (huiminn7): IoT allows ICMPv6 incl. ND and TCP 554 over IPv6, with nft and OVS rules. Report it to
  DaoPhang.
- **YANG:** new revision `2026-12-12`; `2026-12-06` copied to `c1/yang/old/`. Optional leaves `ipv6-address` and
  `ipv6-prefix-length`. The `fd00:4962:` pattern is written case-insensitively by hand (`[fF][dD]00:4962:...`, XSD regex
  has no flags), and `c1/semantic_check.py` still checks containment in `fd00:4962::/32` with `ipaddress`.
- **No `nodad`.** IPv6 addresses are written as C2 writes IPv4; VERIFY waits (with a timeout) until no address is
  `tentative`, then tests.
- **`disable_ipv6`:** if the check shows `net.ipv6.conf.*.disable_ipv6=1`, C4 owns that sysctl like `ip_forward`
  (report it to DaoPhang to tell C2).
- **Isolation over IPv6:** startup and research share `::11`/`::12`, so a ping6 that succeeds proves nothing. The test
  must check that the reply came from the right host (for example the neighbour MAC).
- **Milestones:** M9 = C1, M10 = C4. Do M9a + M10a (tenant-only) first. Start M9b + M10b (full dual-stack) only after
  M9a + M10a pass and ADR-011 is decided. Stop for approval at the end of each.

# C4 design: a safe change pipeline

Status: **v4, final** (2026-12-06). All questions (v1 Q1-Q32, v2 N1-N14, v3 P1-P3) are answered and built in. No open
questions. Copied into the repo from the review draft (`../c4-design-draft/c4-design.md`, verbatim in commit c1e5600);
the next commit resolved every former "T1 to confirm" item against the C4 code at commit 2115c48 (§13) and added the
M0 probe results (§12, `c4/evidence/runner-probes.txt`).

Written from `teras-hub-network/`, read-only: branch `c1-c4`, the plan (`docs/plan/C1-C4-Task-Breakdown.md` §5),
`CLAUDE.md`, `c1/`, `c2/`, `c3/`, `c4/proposals/`, and the C4 code (`c4/run.sh`, `pipeline.sh`, `bootstrap.sh`,
`check.sh`, `render.py`, `constants.py`, `tests/`). No Docker was run for the draft. The M0 probes (§12) have since
tested the tool behaviour it relies on; the PLAN/APPLY/VERIFY/DRIFT commands stay **untested** until the pipeline runs
them.

Tags:

- **[code]**: from the C1/C2/C3 code (file:line given).
- **[T1]**: from the C4 code built so far (M0-M2; "T1" = the review's Terminal 1 session that wrote it). Line numbers
  checked at commit 2115c48.
- **not built yet**: the design needs this in the C4 code and it is not there yet (§13 lists each one and where it goes).
- **[probe]**: shown by a real run in `c4/evidence/runner-probes.txt` (M0).
- **[plan]**: from your plan or `CLAUDE.md`.
- **[decided Qn / Nn / Pn]**: your answer to that question.

Field-by-field mapping: [docs/render-mapping.md](docs/render-mapping.md). Diagram: [docs/diagram.md](docs/diagram.md).
Option C is recorded in [ADR-008](../docs/adr/ADR-008-c4-who-writes-the-c3-area.md).

---

## 1. Where the pipeline runs and who writes what

| Item | Design | Tag |
|---|---|---|
| Documented command | `bash c4/pipeline.sh <stage>` on the host (Git Bash). It runs the committed-intent guard, then `sh c4/run.sh <stage>` in the container: a throwaway one for check/render, `docker exec teras-c4` for plan/apply/verify/drift. | [decided N8], [T1] `pipeline.sh:28-31,49-52` (check/render only; plan/apply/verify/drift and `docker exec`: not built yet) |
| Image | `teras-hub-runner:1` from `c4/runner/Dockerfile`. No Docker socket mounting. | [plan], [T1] |
| Network container | `teras-c4` (override `CONTAINER=`), created by `c4/bootstrap.sh` with label `teras-hub.managed-by=c4-bootstrap`; a container without the label is never removed | [decided], [T1] `bootstrap.sh:11-13,44-55` |
| Container settings | `--privileged --network none`, repo read-only at `/workspace`, only `c4/build/` writable, so no stage can write to `c2/` or `c3/` | [T1] `bootstrap.sh:57-58` |
| Which network | the 10 namespaces inside `teras-c4`; a teammate's `teras-c2` is never touched | [T1] |
| Stages of `run.sh` | `check`, `render` (built); `plan`, `apply`, `apply --reviewed`, `verify`, `drift`, `test` (not built yet) | [T1] `run.sh:6-7,44-57` |
| Language, lock | Python; `fcntl.flock` on `/run/c4-pipeline.lock` inside `teras-c4` | [decided Q30, Q27] |
| Constants | `c4/constants.py` (exists: VTEP prefix, `ip_forward`, `policy.env` keys and limits, nft/OVS names, TX checksum). Also: the comparison templates for flows and nft (§4) and `C3_POLICY_ENV_SUPPORTED = False` (§6.3): **not built yet** (M3, PLAN) | [decided Q10, N14, P3], [T1] `constants.py:11-39` |
| Writes | all network writes in one Python module (a REST layer could go in front later; C5 entry point at M8) | [decided Q29] |
| Out of scope now | IPv6 (README says so until the lecturer answers), C5/C6 intent fields, scheduled drift (C5 can call `drift` at M8) | [decided Q31, Q32, Q23] |

### Exit codes (all stages) [decided N6]

| Code | Meaning |
|---|---|
| 0 | success / no changes |
| 1 | rejected (CHECK), refused (RENDER or PLAN), or failed (APPLY, VERIFY) |
| 2 | could not run (bad usage, missing file or tool, network container missing) |
| 3 | changes pending (PLAN), drift found (DRIFT), or unexpected objects present (PLAN, DRIFT, APPLY) |

CHECK keeps `validate.py`'s 0/1/2 [decided Q15], which fits this table.

### Who writes what (Option C) [decided Q1/Q2; ADR-008, decided N10]

| Area | Objects | Writer |
|---|---|---|
| **C2 area** | routes to the VTEP /32s (VTEPs and routers), addresses, `ip_forward`, tenant bridges, VXLAN interfaces, VTEP ports and host interfaces (MTU, master, up) | **C4**, one command per differing object (§6.2) |
| **C3 area** | nft `inet c3_underlay`, leftover `netdev c3_iot`, OVS daemons, `ovs-iot` settings, ports, flows, TX offload on `iot-a0`/`iot-b0` | **C3's script** `c3/way2-openflow/apply.sh`, one call, only when PLAN shows at least one C3-area change (§6.3) |

ADR-008 records the trade-off: every C3-area change resets the nft counters (C5 must know); one copy of the policy is
**written** (C3's), plus C4's comparison-only copy (§4). ADR-004 covers where the pipeline runs and how it is started
[decided N10].

---

## 2. Stage summary

| Stage | Inputs | Outputs | Writes to the network? |
|---|---|---|---|
| CHECK | intent (`INTENT`, default `c1/intent/teras-hub.yaml`), `c1/yang/` | pass/fail with C1's messages | **No** |
| RENDER | the checked intent | files in `c4/build/` (§4) | **No** |
| PLAN | `c4/build/` + live state from `teras-c4` | printed plan, `c4/build/plan.json` | **No** |
| APPLY | runs CHECK, RENDER, PLAN itself from the committed intent; writes from `c4/build/` only | changed network, apply log | **Yes**, only the planned actions |
| VERIFY | `c4/build/` + live network | pass / fail / KNOWN-FAIL per check | No, except `test_policy.sh`'s short-lived test devices [code] |
| DRIFT | committed intent + live network | drift report | **No** (report only) [decided Q22] |
| REBUILD | the repository | fresh `teras-c4` and network | Yes |

### Committed-intent guard [decided Q13; T1]

`c4/pipeline.sh` (host) passes `COMMIT` and `INTENT_CLEAN` (`yes`/`no`) [T1] `pipeline.sh:36-42,49-52`; `run.sh` prints
them on every run, `MISSING` when started without the wrapper [T1] `run.sh:39-42`. CHECK, RENDER and PLAN only print
them. **APPLY refuses** (exit 1) if either is missing, `INTENT_CLEAN` is not `yes`, or `INTENT` is not the default intent
(the refusal is not built yet; the rule is written down at [T1] `run.sh:13-14` and in ADR-004, to be reviewed at M8).
`INTENT=<test file>` skips the guard for the other stages.

---

## 3. CHECK

**Meets "bad intent is rejected".**

- `c1/validate.py` (YANG via yanglint), then `c1/semantic_check.py`; stops at the first failure [T1] `check.sh:32-33`.
  Evidence: `c4/evidence/pipeline-bad-intent.txt` (M1).
- C4 rule: `access-policy.implementation: nftables` is refused ("only openflow (C3 Way 2) is supported until the lecturer
  answers") [decided Q7]; PLAN refuses it too. **Not built yet**: `check.sh` has no such step, and the YANG module accepts
  `nftables`. RENDER already passes the value on as `IMPLEMENTATION=` in `apply.env` [T1] `render.py:125-130`, so the
  refusal can be added in CHECK without changing RENDER.
- No `ip`, `nft` or `ovs-*` command; no network, no credentials [T1] `check.sh:4`.
- Demo: `INTENT=c1/tests/bad-fail-mode-standalone.yaml bash c4/pipeline.sh check` [T1] `pipeline.sh:6`.

---

## 4. RENDER

Turns the intent into the desired state. Writes only `c4/build/` [plan].

| Output | Content | Used by | Tag |
|---|---|---|---|
| `policy.env` | the 7 keys of `c3/policy.env`, same names and value format | C3's script (via `POLICY_ENV` once supported) and the value check in §6.3 | [decided Q17], [T1] `render.py:101-122`; equal to `c3/policy.env`'s values: `c4/tests/test_render.sh:55` |
| `apply.env` | `IMPLEMENTATION=openflow` (from `access-policy/implementation`, default `openflow`) and `STATEFUL=1` (from `access-policy/stateful`, default `true`) | APPLY: `STATEFUL` is passed to C3's script; `IMPLEMENTATION` lets APPLY refuse anything but `openflow` without reading the intent | [decided; IMPLEMENTATION added 2026-12-06], [T1] `render.py:125-130` |
| `routes` | VTEP and router routes, one per line: `<namespace> <destination> via <gateway> [metric <n>]` | PLAN, APPLY (C2 area) | [T1] `render.py:146-161,171-176`; equal to C2's 8 route lines: `test_render.sh:62-70`; checked live by [T1] `c4/tests/test_render_live.sh` |
| desired state of the other C2-area objects (addresses, bridges, VXLAN, ports, MTU, `ip_forward`) | one object per line with a stable key (name decided in the draft: `desired-state.json`) | PLAN, APPLY | [decided Q17]; **not built yet** (M3, PLAN) |
| `ovs-iot.flows` | the flow table C3's script writes (`c3/way2-openflow/apply.sh:23-32`) | **PLAN only (comparison)** | [decided N1]; template in `constants.py`: **not built yet** (M3) |
| `nft/<vtep>.c3_underlay.nft` (`vtep-a`, `vtep-b`) | the `inet c3_underlay` table C3's script writes (`c3/way1-nftables/apply.sh:19-28`) | **PLAN only (comparison)** | [decided N1]; template: **not built yet** (M3) |
| `plan.json` | written by `plan` (not RENDER) | `apply --reviewed` | [decided P2] |

**Comparison-only files** [decided N1]: APPLY never writes from `ovs-iot.flows` or `nft/*.nft`; C3's script writes the C3
area. `c4/tests/test_render_matches_c3.sh` proves that after C3's script runs, the live flows and nft rules equal these
files (evidence `c4/evidence/render-matches-c3.txt`) [decided N13]. If C3 adds a print-only mode, switch to it and drop
our copy.

**RENDER refuses** (exit 1, nothing written, printed as `RENDER REFUSED: <reason>. Nothing was written.`)
[decided Q8, Q9; T1 `render.py:16-25` (rules), `:59-143` (checks), `:235-239` (message)]. Built, with this wording
(`{...}` = filled in from the intent):

| Condition | Message | Where |
|---|---|---|
| not exactly two VTEPs | `exactly 2 VTEPs are supported (policy.env has *_A and *_B keys), the intent has {n}: {names}` | `render.py:62-65` |
| `accept-vxlan-from` without exactly one address | `VTEP {name}: accept-vxlan-from must have exactly one address (C3's nft rule takes one peer), it has {n}: {addresses}` | `render.py:68-71` |
| `accept-vxlan-from` is not the other VTEP's address | `VTEP {name} accepts VXLAN from {peer}, but the other VTEP ({other}) has address {address}: they must agree` | `render.py:72-74` |
| not exactly one restricted tenant | `exactly 1 restricted tenant is supported (policy.env has one set of IOT_* keys), the intent has {n}: {names}` | `render.py:81-84` |
| the restricted tenant is not in the tenant list | `restricted tenant {tenant} is not in tenants/tenant` | `render.py:89` |
| the restricted tenant has not exactly one host on each VTEP | `tenant {tenant} must have exactly one host on VTEP {vtep} (policy.env has one IOT_PORT per VTEP), it has {n}` | `render.py:92-98` |
| a `policy.env` value with characters other than `A-Z a-z 0-9 . _ -` | `policy.env {key}: value {value!r} has characters a shell file cannot hold safely` | `render.py:48,119-120` |
| not exactly one link between a VTEP and a path router | `exactly one link must join {node1} and {node2} to render the route, the intent has {n}` | `render.py:133-143` |

The last three were added in the code beyond the draft's list. The one-host rule applies to the restricted tenant only
(it fills `IOT_PORT_A`/`IOT_PORT_B`), not to every tenant. Unit tests: `c4/tests/test_render_rules.py` (17 cases;
evidence `c4/evidence/pipeline-render.txt`). "A"/"B" = VTEP names sorted [T1] `render.py:61`. VXLAN `remote` = the other
VTEP; nft peer = `accept-vxlan-from`. An intent rejected by CHECK is refused again inside RENDER (`render.py:220-234`),
and an `OUTDIR` outside `c4/build/` is exit 2 (`render.py:188-191,214-217`).

---

## 5. PLAN

### 5.1 How it compares

1. Read live state (§5.2, read-only).
2. Normalise: drop counters, stats, flow `duration`/`idle_age`, ifindexes, MACs. nft prints VNIs in hex and `priority 0`
   as `priority filter` [code] `c3/evidence/way1-rules-vtep-a.txt:3,5`; the same in our image's nftables 1.0.9 [probe 1].
   Flows: `ovs-ofctl diff-flows` against `ovs-iot.flows`; nft: normalised `nft -s list table` against
   `nft/<vtep>.c3_underlay.nft`.
   - [probe 1] `nft -s` drops the counters (`counter drop`, no `packets N bytes M`). `nft -j -s` also works: JSON with
     the VNIs as decimal (`"set": [1001, 1002, 1003]`), `"prio": 0`, `"policy": "accept"` and `"counter": null`, so a
     JSON comparison would need no hex or `priority filter` normalisation. Text or JSON is an M3 choice.
   - [probe 2] `diff-flows` needs a file in `--no-stats` form (one flow per line, no header). A raw `dump-flows` file
     fails at its first line, `OFPST_FLOW reply (OF1.3) ...`: `ovs-ofctl: ...:1: must specify an action`, exit 1.
     (With the header removed, a dump with `duration`/`n_packets` still compared equal, so stats are ignored; PLAN keeps
     `--no-stats` files.) Exit 0 = equal, **exit 2 = different** (not an error), exit 1 = could not compare.
     `diff-flows A B` marks `-` = only in A, `+` = only in B. With `diff-flows ovs-iot <file>`: `-` = in the switch
     only (extra flow, `- delete`), `+` = in the file only (missing flow, `+ create`). Output form:
     `-table=1 priority=90,ct_state=+new+trk,tcp,tp_dst=554 actions=ct(commit),NORMAL` (OVS reorders `ct_state` flags
     and omits `table=0`).
3. Compare by key:
   - missing -> `+ create`; different -> `~ update` (a metric change is one `~ update` [decided Q6]).
   - **Deleted only if owned by name** [decided N5]: VTEP /32 routes (in VTEPs and routers), and the VXLAN interfaces
     and bridges named in the intent -> `- delete`.
   - **Extra flows, and extra rules in chain `input` of `c3_underlay`** -> `- delete [C3 area]`, removed by calling C3's
     script: it runs `replace-flows` (`c3/way2-openflow/apply.sh:77`) and flushes the table (`c3/way1-nftables/apply.sh:18`)
     [decided N4].
   - **Extra chain in `c3_underlay`** -> `! unexpected`, never deleted; VERIFY fails until it is removed by hand
     [decided P1]. (`flush table` probably keeps chains, so C3's script would not remove it; still not checked in our
     image, §12.)
   - **Extra `ovs-iot` ports** -> `! unexpected`, never deleted [decided N4].
   - **Any other device or object** not in the intent (`badvni`, `rogue`, unknown nft tables, ...) -> `! unexpected`,
     report only [decided N5].
4. **Refusals** (exit 1, nothing applied). PLAN prints **every** reason that applies [decided N11]:
   - `needs rebuild`: the intent changes a namespace, a veth link or an interface name [decided Q3].
   - `not supported by C3's apply.sh; needs a C3 change`: the intent changes `vxlan-dstport`, the OVS bridge name,
     building-iot's `vxlan-interface`, or the IoT host interface names [decided Q1].
   - `policy change needs c3-policy-env-override.diff (C3)`: a C3-area change is needed, `C3_POLICY_ENV_SUPPORTED` is
     `False`, and the rendered `policy.env` values differ from `c3/policy.env`'s [decided N3, P3] (§6.3).
   - `implementation nftables not supported` [decided Q7].
5. Order: C2 area before C3 area; deletes in reverse order [plan] §5.4.

Exit [decided N6]: 0 nothing to do; 3 changes pending or unexpected objects; 1 refused; 2 could not run.

### 5.2 The exact read-only commands PLAN uses

All inside `teras-c4`. OVS commands have `OVS_RUNDIR=/var/run/c3-ovs/<vtep>` in front [code] `apply.sh:49` and
`--timeout=2` [code] `remove.sh:8`.

| What | Command | Area | Desired value from |
|---|---|---|---|
| Namespaces | `ip netns list` | (rebuild check) | `c2/setup_underlay.sh:13`, `c2/setup_overlays.sh:25-30` |
| Links: kind, MTU, master, state, VXLAN id/local/remote/port | `ip -n <ns> -d -j link show` [probe 4]: kind = `linkinfo.info_kind` (`"vxlan"`); VXLAN fields in `linkinfo.info_data`: `id`, `local`, `remote`, `port` (the dstport); `mtu`, `master`, `flags`, `operstate` at the top level. An OVS userspace port (`va-iot0`) has no `master` [probe 6] | C2 (+ unexpected devices) | `c2/setup_underlay.sh:29-39`, `c2/setup_overlays.sh:47-79` |
| Addresses incl. VTEP `lo` /32 | `ip -n <ns> -j addr show` | C2 | `c2/setup_underlay.sh:35-36,54-55` |
| VTEP routes (all to the peer /32) | `ip -n vtep-a -j route show 10.62.255.2/32`; `ip -n vtep-b -j route show 10.62.255.1/32` | C2 | `c2/setup_underlay.sh:65-69` |
| Router routes | `ip -n <r> -j route show 10.62.255.1/32`; `ip -n <r> -j route show 10.62.255.2/32` | C2 | `c2/setup_underlay.sh:58-61` |
| Forwarding | `ip netns exec <r> sysctl -n net.ipv4.ip_forward` | C2 | `c2/setup_underlay.sh:50-51` |
| Host interface / address | `ip -n <host> -d -j link show <if>`; `ip -n <host> -j addr show dev <if>` | C2 | `c2/setup_overlays.sh:44-45,54-55` |
| nft tables present | `ip netns exec <vtep> nft list tables` | C3 (+ unexpected tables) | `c3/way2-openflow/apply.sh:14-15` |
| nft underlay table (rules and chains) | `ip netns exec <vtep> nft -s list table inet c3_underlay` (or `nft -j -s ...`, [probe 1]) | C3 (+ unexpected chains) | `c4/build/nft/<vtep>.c3_underlay.nft` |
| OVS daemons | `ovs-appctl -t ovsdb-server version`; `ovs-appctl -t ovs-vswitchd version` | C3 | `apply.sh:52-62` |
| OVS bridge, fail mode, controller, datapath | `ovs-vsctl --timeout=2 list-br`; `get-fail-mode ovs-iot`; `get-controller ovs-iot`; `get bridge ovs-iot datapath_type` | C3 | `apply.sh:65-66` |
| OVS ports | `ovs-vsctl --timeout=2 list-ports ovs-iot` | C3 (+ unexpected ports) | `apply.sh:67-70` |
| Flows | `ovs-ofctl -O OpenFlow13 diff-flows ovs-iot /workspace/c4/build/ovs-iot.flows` (and `--no-stats dump-flows` for the printout); exit 2 = differences [probe 2] | C3 | `c4/build/ovs-iot.flows` |
| `ovs-iot` up | `ip -n <vtep> -j link show ovs-iot` | C3 | `apply.sh:71` |
| TX offload | `ip netns exec iot-a ethtool -k iot-a0`; `ip netns exec iot-b ethtool -k iot-b0`; desired line `tx-checksumming: off` (ethtool 6.7 [probe 5]; `st-a0` shows `on`) | C3 | `apply.sh:72-76` [decided Q11] |

Not tracked: the empty `br-iot` under Way 2 [decided Q11]. PLAN never starts a daemon and never runs a write command.

### 5.3 Printed plan [decided Q16 format]

```
PLAN  intent c1/intent/teras-hub.yaml @ <commit>
  ~ update      route vtep-a 10.62.255.2/32 via 10.62.0.10  metric 200 -> 250
  ~ update      ovs-bridge vtep-b/ovs-iot  fail-mode standalone -> secure      [C3 area]
  - delete      flow vtep-a/ovs-iot table=1 ... tcp,tp_dst=23                  [C3 area]
  ! unexpected  vxlan r2/rogue (not managed; not deleted)
  = <N> resources unchanged
Plan: 0 to create, 2 to update, 1 to delete, 1 unexpected.
```

---

## 6. APPLY

**Meets "apply" and, with PLAN, "running twice changes nothing".**

### 6.1 Rules

- **Two forms** [decided P2, replaces the Q16 answer]:
  - `apply`: runs CHECK, RENDER and PLAN itself from the committed intent, prints the plan and applies it. No saved plan
    needed. Bootstrap and the second-run demo use this form.
  - `apply --reviewed`: the same, then compares the new plan with the saved `c4/build/plan.json` (from an earlier
    `plan`); if they differ it refuses (exit 1: "network changed since PLAN, run plan again"). After a successful run it
    deletes `plan.json`, so a reviewed plan is applied only once.
- No provenance file [decided N9]. The write step reads only `c4/build/`.
- Guard (§2) and lock first.
- Empty plan -> "nothing to apply", no write command, exit 0.
- Order: C2-area actions, then one call of C3's script if there is any C3-area action.
- Re-creating `vx-iot` (e.g. new VNI) also schedules C3's script, so it goes back into `ovs-iot` [decided N12]. The §6.3
  rule applies to that call too.
- Unexpected objects: APPLY carries out the planned actions, prints the unexpected objects, and **exits 3**; VERIFY then
  fails on them through its final PLAN [decided N7].
- Stops at the first failed command, prints what was applied, what failed and what was not applied. No automatic
  rollback [decided Q21].
- `ovs-iot` is never in standalone: C3's script creates it with `fail-mode=secure` in one transaction and adds ports before
  flows, so for that moment IoT traffic is dropped, not let through [code] `apply.sh:65-77`.

### 6.2 C2 area: the commands C4 runs

| Action | Command (inside `teras-c4`) | Same as |
|---|---|---|
| route metric change (one `~ update`) | add new first, then delete old [decided Q6]: `ip -n vtep-a route replace 10.62.255.2/32 via 10.62.0.10 metric 250`, then `ip -n vtep-a route del 10.62.255.2/32 via 10.62.0.10 metric 200` | `c2/setup_underlay.sh:63-69` |
| route create / delete (owned: VTEP /32 routes) | `ip -n <ns> route replace <dst> via <gw> [metric <m>]` / `ip -n <ns> route del <dst> via <gw> [metric <m>]` | `c2/setup_underlay.sh:58-69` |
| address | `ip -n <ns> addr replace <a>/<len> dev <if>` / `ip -n <ns> addr del ...` | `c2/setup_underlay.sh:35-36,54-55`; `c2/setup_overlays.sh:44-45` |
| forwarding | `ip netns exec <r> sysctl -qw net.ipv4.ip_forward=1` | `c2/setup_underlay.sh:50-51` |
| tenant bridge (named in the intent) | `ip -n <vtep> link add <br> type bridge`; `ip -n <vtep> link set <br> up` / `ip -n <vtep> link del <br>` | `c2/setup_overlays.sh:47-52` |
| VXLAN create (named in the intent) | `ip -n vtep-a link add vx-st type vxlan id 1001 local 10.62.255.1 remote 10.62.255.2 dstport 4789`, then MTU, master, up | `c2/setup_overlays.sh:63-79` |
| VXLAN id/local/remote change | delete and re-create; `vx-iot` also schedules C3's script. [probe 3] on a throwaway **DOWN** device in namespace `c4-probe`: `id` cannot change in place (`Error: Cannot change VNI.`, exit 2), nor can `dstport` (`Error: Cannot change port.`, exit 2; a dstport change is refused by PLAN anyway, §5.1); `local` and `remote` did change in place (exit 0). Not tested on an UP device or a live tenant interface, so the design keeps delete and re-create for all three | - |
| MTU, master, up | `ip -n <ns> link set <if> mtu 1450 master <br>`; `ip -n <ns> link set <if> up` (IoT ports: no `master`) | `c2/setup_overlays.sh:54-61,75-79` |

### 6.3 C3 area: one call

Which call depends on `C3_POLICY_ENV_SUPPORTED` in `c4/constants.py` [decided P3; **not built yet**, M3]. It starts as
`False` (true today: `POLICY_ENV` appears nowhere in `c3/`) and is flipped in its own commit when C3 merges
`c4/proposals/c3-policy-env-override.diff`.

- `True`:

  ```sh
  . /workspace/c4/build/apply.env                     # IMPLEMENTATION=openflow, STATEFUL=1
  POLICY_ENV=/workspace/c4/build/policy.env STATEFUL=$STATEFUL sh c3/way2-openflow/apply.sh
  ```

- `False` [decided N3]: if the rendered `policy.env` values equal `c3/policy.env`'s values (the same value comparison as
  M2 test, `c4/tests/test_render.sh:38-40,55`), APPLY runs `STATEFUL=$STATEFUL sh c3/way2-openflow/apply.sh` as it is.
  If they differ, PLAN refuses: `policy change needs c3-policy-env-override.diff (C3)`.

`c4/tests/test_render_matches_c3.sh` fails if the setting and C3's `apply.sh` disagree about `POLICY_ENV` (setting
`True` but `apply.sh` does not read `POLICY_ENV`, or the other way round) [decided P3].

What C3's script does every time [code]: re-runs Way 1, which flushes and rewrites `inet c3_underlay` in one `nft -f`
batch (**resets the counters**; C5 must know) and creates then deletes `netdev c3_iot` (`way2:14-15`, `way1:16-56`);
starts any OVS daemon that is down (`way2:52-62`); sets `datapath_type`, `fail-mode=secure`, removes the controller, moves
the IoT ports into `ovs-iot`, sets it up, turns TX offload off, and runs `replace-flows` (`way2:65-77`).

**nft safety relies on `nft -f` atomicity** [decided N2]: a batch is one transaction, so a failed batch changes nothing
(still not shown in our image, §12).
C4 runs no `nft -c`. (C3's scripts do not run `nft -c` either, `way1:16,36`; suggested to C3, §11.)

### 6.4 Rollback [decided Q28]

`git revert <commit>` then `bash c4/pipeline.sh apply` converges back. After a failure halfway, re-run (converges); test
once.

---

## 7. VERIFY

Order [decided Q19]: tests first, **PLAN last**, so leftovers fail VERIFY. Exit 0 pass, 1 fail.

| # | Check | Command | Pass when | Tag |
|---|---|---|---|---|
| 1 | Policy | `sh c3/tests/test_policy.sh` (with `POLICY_ENV=/workspace/c4/build/policy.env` when `C3_POLICY_ENV_SUPPORTED` is `True`) | `PASS: 7`, `FAIL: 0` | [code] `test_policy.sh:67-70` |
| 2 | Topology | `sh c2/tests/test_topology.sh` | 30 PASS, or 28 PASS with exactly `vtep-a: va-iot0 belongs to br-iot` and `vtep-b: vb-iot0 belongs to br-iot` failing, shown as **KNOWN-FAIL** with a pointer to `c4/proposals/c2-iot-bridge-parameter.diff`. Any other failure fails. | [decided Q18] |
| 3 | Underlay health | `sh c2/tests/check_underlay_health.sh` | 4 `[HEALTHY]` | [code] |
| 4 | Fail mode, both VTEPs | `OVS_RUNDIR=/var/run/c3-ovs/<vtep> ovs-vsctl --timeout=2 get-fail-mode ovs-iot` | `secure` | [plan] |
| 5 | No controller, both VTEPs | `... ovs-vsctl --timeout=2 get-controller ovs-iot` | empty | ADR-003 |
| 6 | OVS running, both VTEPs | `... ovs-appctl -t ovs-vswitchd version` | answers | [plan] |
| 7 | State (last) | PLAN | 0 differences, 0 unexpected | [decided Q19, N7, P1] |

Once C2 applies its diff, check 2 runs with `IOT_BRIDGE_EXPECTED=ovs-iot` and must give 30/30.

Pipeline tests outside VERIFY [decided Q20, N13]:

| Test | What | Evidence |
|---|---|---|
| `c4/tests/test_isolation.sh` | startup cannot reach research (same addresses); until C2 owns such a test | `c4/evidence/isolation.txt` |
| `c4/tests/test_failover.sh` | R1 down -> traffic still flows over R2 (takes a link down, so not in every VERIFY) | `c4/evidence/failover.txt` |
| `c4/tests/test_render_matches_c3.sh` | after C3's script runs, live flows and nft rules equal `ovs-iot.flows` and `nft/*.nft`; fails if `C3_POLICY_ENV_SUPPORTED` and C3's `apply.sh` disagree about `POLICY_ENV` | `c4/evidence/render-matches-c3.txt` |
| `c4/tests/test_render_live.sh` (exists, [T1]) | rendered `routes` equal the live routes (read-only) | `c4/evidence/pipeline-render.txt` |

---

## 8. DRIFT

**Meets "hand changes are detected".** Report only; correcting = `bash c4/pipeline.sh apply` [decided Q22].
`run.sh drift` = CHECK (committed intent) + RENDER + PLAN, never writes. Exit 0 no drift, 3 drift or unexpected objects
[decided N6].

| Hand change (plan §5.8) | Seen by | Expected line | Fixed by `apply` through |
|---|---|---|---|
| `OVS_RUNDIR=/var/run/c3-ovs/vtep-b ovs-vsctl set-fail-mode ovs-iot standalone` | `get-fail-mode` | `~ update ovs-bridge vtep-b/ovs-iot fail-mode standalone -> secure [C3 area]` | C3's script |
| add a telnet flow | `diff-flows` vs `ovs-iot.flows` | `- delete flow vtep-a/ovs-iot ... tp_dst=23 [C3 area]` | C3's script (`replace-flows`) |
| `ip -n vtep-a route replace 10.62.255.2/32 via 10.62.0.10 metric 50` | `route show` | `- delete route vtep-a 10.62.255.2/32 via 10.62.0.10 metric 50` | C4 (`route del`) |
| delete the VTEP peer rule | `nft -s list table` vs `nft/vtep-a.c3_underlay.nft` | `~ update nft vtep-a/inet c3_underlay [C3 area]` | C3's script (flush + rewrite) |
| add a chain to `c3_underlay` | `nft -s list table` | `! unexpected nft chain vtep-a/inet c3_underlay/<name>` | not fixed: remove by hand (P1) |

---

## 9. REBUILD [decided Q25, Q26]

`bash c4/bootstrap.sh` (host, Git Bash) [T1]: build the image; remove `teras-c4` only if labelled, else stop; `docker run`
(privileged, `--network none`, repo read-only, `c4/build/` writable); inside: C2's `setup_underlay.sh` and
`setup_overlays.sh`, then `STATEFUL=1 sh c3/way2-openflow/apply.sh`. Then plain `bash c4/pipeline.sh apply` (no saved plan
needed, P2) converges -> 37 tests (or 35 + 2 KNOWN-FAIL), 0 differences.

---

## 10. How each brief requirement is met

| Brief requirement | Stage(s) | How | Evidence [plan] §5.12 | Demo |
|---|---|---|---|---|
| check -> plan -> apply -> verify | all | §3-§7 | `c4/evidence/pipeline-apply.txt` | `bash c4/pipeline.sh plan`, then `bash c4/pipeline.sh apply --reviewed` |
| Running twice changes nothing | PLAN + APPLY | second plain `apply` re-plans: empty -> no write, C3's script not called, so nft counters and flow `duration` keep growing | `c4/evidence/pipeline-second-run.txt` | `bash c4/pipeline.sh apply` twice |
| Hand changes detected | DRIFT | §8 | `c4/evidence/pipeline-drift.txt` | hand change, then `bash c4/pipeline.sh drift` |
| Bad intent rejected | CHECK | §3; PLAN's live read identical before and after | `c4/evidence/pipeline-bad-intent.txt` | `INTENT=c1/tests/bad-fail-mode-standalone.yaml bash c4/pipeline.sh check` |
| Rebuild from the repository | REBUILD | §9 | `c4/evidence/pipeline-rebuild.txt` | fresh clone, `bash c4/bootstrap.sh`, `bash c4/pipeline.sh apply` |
| C4 ADRs | - | ADR-004: where the pipeline runs and how it starts (incl. the guard); ADR-008: Option C | `docs/adr/` | [decided N10] |

---

## 11. Suggestions for C3 (to send with the proposals; not changes we make)

1. Apply `c4/proposals/c3-policy-env-override.diff` (drafted, not yet sent). C4 then flips `C3_POLICY_ENV_SUPPORTED`.
2. Run `nft -c -f` before `nft -f` in `way1-nftables/apply.sh` [decided N2].
3. In the same `nft -f` batch, use `add table inet c3_underlay` + `delete table inet c3_underlay` + `table inet c3_underlay
   { ... }` instead of `flush table`, so a hand-added extra chain is removed too [decided P1]. (That `flush table` keeps
   chains is not yet checked in our image.)
4. A print-only mode (print the flow table and nft batch without applying), so C4 can drop its comparison copy [decided N1].
5. Flow cookies for pipeline-owned flows (`measure/scale.sh` already uses `0xc3` for test flows) [decided Q12].

Other note: resolved. `CLAUDE.md` "Running things" keeps `teras-c2` (teammates still use it for C2/C3) and now also
has the C4 line `bash c4/pipeline.sh <stage>` (container `teras-c4`), added in commit 7d1eb3f.

---

## 12. Tool behaviour: verified by the M0 probes, and what is still not verified

Verified in the pipeline image (`teras-hub-runner:1`, `sha256:3cb1e9d9...`) on the live network in `teras-c4`, read-only
except probe 3. Evidence: `c4/evidence/runner-probes.txt` (commit c30b70b), written by `c4/make_evidence.sh`.

| # | Draft item | Result |
|---|---|---|
| 1 | `nft -s list table` output in nftables 1.0 | nftables v1.0.9. `nft -s` shows `type filter hook input priority filter; policy accept;`, the VNIs as `{ 0x3e9, 0x3ea, 0x3eb }` and `counter drop` without packet counts (plain `nft list` shows `counter packets 0 bytes 0`). `nft -j -s` works: decimal VNIs, `"prio": 0`, `"counter": null`. |
| 2 | `diff-flows` output in OVS 2.17, signs, stats | OVS 2.17.9. Needs a `--no-stats` file: a raw `dump-flows` file fails at its header line (`must specify an action`, exit 1). Stats are ignored once the header is gone. `-` = only in the first argument, `+` = only in the second; exit 0 equal, exit 2 different. |
| 3 | VXLAN id/local/remote/dstport in place | Tested only on a throwaway **DOWN** device (namespace `c4-probe`, since deleted; 10 namespaces before and after). `id`: `Error: Cannot change VNI.` (exit 2). `dstport`: `Error: Cannot change port.` (exit 2). `local`, `remote`: changed in place (exit 0). So a VNI or dstport change means delete and re-create. |
| 4 | `ip -d -j link show` field names (iproute2 6.9) | `linkinfo.info_kind` = `"vxlan"`; `linkinfo.info_data` keys: `ageing df external id l2miss l3miss learning local localbypass port port_range proxy remcsum_rx remcsum_tx remote rsc ttl udp_csum udp_zero_csum6_rx udp_zero_csum6_tx` (dstport is `port`). `master` is top-level (`"br-st"`), with `info_slave_kind` `"bridge"`. |
| 5 | `ethtool -k` TX checksum text (ethtool 6.7) | `iot-a0`, `iot-b0`: `tx-checksumming: off` (`tx-checksum-ip-generic: off`, `tx-checksum-sctp: off`). `st-a0`: `tx-checksumming: on`. |
| 6 | OVS userspace ports and kernel `master` | `va-iot0` (in `ovs-iot`) has no `master`; `va-st0` shows `master br-st`. |

Still not verified (to show at M3 or later, in our image):

- That `nft -f` applies a batch as one transaction (relied on, §6.3; worth showing once).
- That `flush table` keeps chains (and sets), so an extra chain survives C3's script (§5.1, P1).
- That `local`/`remote` can change in place on an UP, live VXLAN interface (probe 3 used a DOWN device). Not needed
  while the design deletes and re-creates.
- That `diff-flows` accepts the rendered `ovs-iot.flows` in C3's `table=0,priority=...,actions=...` syntax (the probe
  used `--no-stats` dump files; C3's `replace-flows` reads that syntax, so it is expected to work). Shown by
  `test_render_matches_c3.sh` (M3).

---

## 13. The former "T1 to confirm" items, resolved against the code (commit 2115c48)

No open questions remain. Each item is either **built** (file:line) or **not built yet** (and where it will go).

| Item | Where | State |
|---|---|---|
| RENDER refusals and their wording | `c4/render.py:16-25,59-143,235-239` | **built**: the 8 conditions and exact messages in §4 (the draft's 5, plus "restricted tenant not in tenants/tenant", unsafe `policy.env` value, and "exactly one link"). The one-host rule applies to the restricted tenant only. Tested: `c4/tests/test_render_rules.py` 17/0, `test_render.sh` 13/0 (`c4/evidence/pipeline-render.txt`) |
| `apply.env` content | `c4/render.py:125-130` | **built**: `IMPLEMENTATION=openflow` and `STATEFUL=1` (the draft had only `STATEFUL=1`) |
| `routes` file | `c4/render.py:146-161,171-176` | **built**; equal to C2's 8 route lines and to the live routes |
| desired-state file for addresses, bridges, VXLAN, ports, MTU, `ip_forward` | `c4/render.py` | **not built yet**: only `routes`. M3 (PLAN needs it); name in the draft: `desired-state.json` |
| comparison templates for `ovs-iot.flows` and `nft/<vtep>.c3_underlay.nft` | `c4/constants.py` | **not built yet** (M3). The nft/OVS **names** they use are there (`constants.py:26-36`) |
| `C3_POLICY_ENV_SUPPORTED = False` | `c4/constants.py` | **not built yet** (M3; PLAN's §6.4 refusal reads it). `POLICY_ENV` still appears nowhere in `c3/` |
| `nftables` refused in CHECK (and PLAN) | `c4/check.sh` | **not built yet**. The YANG module accepts `nftables`; RENDER writes it to `apply.env` (`render.py:128`) |
| stages `plan`, `apply`, `apply --reviewed`, `verify`, `drift`, `test` | `c4/run.sh:44-57`, `c4/pipeline.sh:28-31` | **not built yet**: only `check`, `render` (M3 adds `plan`) |
| `pipeline.sh` uses `docker exec teras-c4` for network stages | `c4/pipeline.sh:49-52` | **not built yet**: check/render run in a throwaway `docker run --rm --network none` container, which is right for them (no network needed) |
| APPLY refuses without `COMMIT`/`INTENT_CLEAN=yes` | `c4/run.sh:13-14`; `pipeline.sh:36-42` passes them | **not built yet** (APPLY milestone); the values are passed and printed today |
| Line numbers cited from the C4 code | whole document | **re-checked**: `bootstrap.sh:11-13,44-55,57-58`, `run.sh:6-7,13-14`, `check.sh:4`, `pipeline.sh:6`, `constants.py:11-39` were still right; `pipeline.sh:34-40,49` -> `36-42,49-52`, `render.py:99/123/142` -> `101/125/146`, `render.py:16-18,62-94` -> as above, `test_render.sh:54` -> `55` |
| §11 note on `CLAUDE.md` | `CLAUDE.md` "Running things" | **resolved**: C4 line added in commit 7d1eb3f |
| §12 "not verified" items | `c4/evidence/runner-probes.txt` | **5 of 7 verified** by the M0 probes (§12); `nft -f` atomicity and `flush table` keeping chains are still open |

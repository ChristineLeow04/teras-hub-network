# C4 design: a safe change pipeline

Status: **v4, final draft for DaoPhang** (2026-12-06). All questions (v1 Q1-Q32, v2 N1-N14, v3 P1-P3) are answered and
built in. No open questions. Items marked **T1 to confirm** depend on Terminal 1's code.

Written from `teras-hub-network/`, read-only: branch `c1-c4`, the plan (`docs/plan/C1-C4-Task-Breakdown.md` §5),
`CLAUDE.md`, `c1/`, `c2/`, `c3/`, `c4/proposals/`, and Terminal 1's C4 work in progress (`c4/run.sh`, `pipeline.sh`,
`bootstrap.sh`, `check.sh`, `render.py`, `constants.py`, `tests/`). No Docker was run for this design, so every command
is **untested** until the pipeline runs it.

Tags:

- **[code]**: from the C1/C2/C3 code (file:line given).
- **[T1]**: from Terminal 1's C4 files as they are now.
- **T1 to confirm**: the design needs this in Terminal 1's code; not there yet, or may change.
- **[plan]**: from your plan or `CLAUDE.md`.
- **[decided Qn / Nn / Pn]**: your answer to that question.

Field-by-field mapping: `render-mapping.md`. Diagram: `diagram.md`.

---

## 1. Where the pipeline runs and who writes what

| Item | Design | Tag |
|---|---|---|
| Documented command | `bash c4/pipeline.sh <stage>` on the host (Git Bash). It runs the committed-intent guard, then `sh c4/run.sh <stage>` in the container: a throwaway one for check/render, `docker exec teras-c4` for plan/apply/verify/drift. | [decided N8], [T1] `pipeline.sh` (plan/apply/verify/drift: T1 to confirm) |
| Image | `teras-hub-runner:1` from `c4/runner/Dockerfile`. No Docker socket mounting. | [plan], [T1] |
| Network container | `teras-c4` (override `CONTAINER=`), created by `c4/bootstrap.sh` with label `teras-hub.managed-by=c4-bootstrap`; a container without the label is never removed | [decided], [T1] `bootstrap.sh:11-13,44-55` |
| Container settings | `--privileged --network none`, repo read-only at `/workspace`, only `c4/build/` writable, so no stage can write to `c2/` or `c3/` | [T1] `bootstrap.sh:57-58` |
| Which network | the 10 namespaces inside `teras-c4`; a teammate's `teras-c2` is never touched | [T1] |
| Stages of `run.sh` | `check`, `render` (built); `plan`, `apply`, `apply --reviewed`, `verify`, `drift`, `test` (T1 to confirm) | [T1] `run.sh:6-7` |
| Language, lock | Python; `fcntl.flock` on `/run/c4-pipeline.lock` inside `teras-c4` | [decided Q30, Q27] |
| Constants | `c4/constants.py` (exists: VTEP prefix, `ip_forward`, `policy.env` limits, nft/OVS names, TX checksum). Also: the comparison templates for flows and nft (§4) and `C3_POLICY_ENV_SUPPORTED = False` (§6.3): **T1 to confirm** | [decided Q10, N14, P3], [T1] `constants.py:11-39` |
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

`c4/pipeline.sh` (host) passes `COMMIT` and `INTENT_CLEAN` (`yes`/`no`) [T1] `pipeline.sh:34-40,49`. CHECK, RENDER and
PLAN only print them. **APPLY refuses** (exit 1) if either is missing, `INTENT_CLEAN` is not `yes`, or `INTENT` is not
the default intent [T1] `run.sh:13-14`. `INTENT=<test file>` skips the guard for the other stages.

---

## 3. CHECK

**Meets "bad intent is rejected".**

- `c1/validate.py` (YANG via yanglint), then `c1/semantic_check.py`; stops at the first failure [T1] `c4/check.sh`.
- C4 rule: `access-policy.implementation: nftables` is refused ("only openflow (C3 Way 2) is supported until the lecturer
  answers") [decided Q7]; PLAN refuses it too. **T1 to confirm** (not in `check.sh` yet).
- No `ip`, `nft` or `ovs-*` command; no network, no credentials [T1] `check.sh:4`.
- Demo: `INTENT=c1/tests/bad-fail-mode-standalone.yaml bash c4/pipeline.sh check` [T1] `pipeline.sh:6`.

---

## 4. RENDER

Turns the intent into the desired state. Writes only `c4/build/` [plan].

| Output | Content | Used by | Tag |
|---|---|---|---|
| `policy.env` | the 7 keys of `c3/policy.env`, same names and value format | C3's script (via `POLICY_ENV` once supported) and the value check in §6.3 | [decided Q17], [T1] `render.py:99` |
| `apply.env` | `STATEFUL=1` | APPLY, passed to C3's script | [decided], [T1] `render.py:123` |
| `routes` | VTEP and router routes | PLAN, APPLY (C2 area) | [T1] `render.py:142`; checked live by [T1] `c4/tests/test_render_live.sh` |
| desired state of the other C2-area objects (addresses, bridges, VXLAN, ports, MTU, `ip_forward`) | one object per line with a stable key | PLAN, APPLY | [decided Q17]; file layout **T1 to confirm** |
| `ovs-iot.flows` | the flow table C3's script writes (`c3/way2-openflow/apply.sh:23-32`) | **PLAN only (comparison)** | [decided N1]; template in `constants.py`: **T1 to confirm** |
| `nft/<vtep>.c3_underlay.nft` (`vtep-a`, `vtep-b`) | the `inet c3_underlay` table C3's script writes (`c3/way1-nftables/apply.sh:19-28`) | **PLAN only (comparison)** | [decided N1]; template: **T1 to confirm** |
| `plan.json` | written by `plan` (not RENDER) | `apply --reviewed` | [decided P2] |

**Comparison-only files** [decided N1]: APPLY never writes from `ovs-iot.flows` or `nft/*.nft`; C3's script writes the C3
area. `c4/tests/test_render_matches_c3.sh` proves that after C3's script runs, the live flows and nft rules equal these
files (evidence `c4/evidence/render-matches-c3.txt`) [decided N13]. If C3 adds a print-only mode, switch to it and drop
our copy.

**RENDER refuses** (exit 1, nothing written) [decided Q8, Q9; T1 `render.py:16-18,62-94`, **T1 to confirm** final
wording]: not exactly two VTEPs; more than one restricted tenant; `accept-vxlan-from` with other than exactly one address,
or not the other VTEP's address; a tenant without exactly one host on each VTEP (`render.py:94`). "A"/"B" = VTEP names
sorted. VXLAN `remote` = the other VTEP; nft peer = `accept-vxlan-from`.

---

## 5. PLAN

### 5.1 How it compares

1. Read live state (§5.2, read-only).
2. Normalise: drop counters, stats, flow `duration`/`idle_age`, ifindexes, MACs. nft prints VNIs in hex and `priority 0`
   as `priority filter` [code] `c3/evidence/way1-rules-vtep-a.txt:3,5`. Flows: `ovs-ofctl diff-flows` against
   `ovs-iot.flows`; nft: normalised `nft -s list table` against `nft/<vtep>.c3_underlay.nft`.
3. Compare by key:
   - missing -> `+ create`; different -> `~ update` (a metric change is one `~ update` [decided Q6]).
   - **Deleted only if owned by name** [decided N5]: VTEP /32 routes (in VTEPs and routers), and the VXLAN interfaces
     and bridges named in the intent -> `- delete`.
   - **Extra flows, and extra rules in chain `input` of `c3_underlay`** -> `- delete [C3 area]`, removed by calling C3's
     script: it runs `replace-flows` (`c3/way2-openflow/apply.sh:77`) and flushes the table (`c3/way1-nftables/apply.sh:18`)
     [decided N4].
   - **Extra chain in `c3_underlay`** -> `! unexpected`, never deleted; VERIFY fails until it is removed by hand
     [decided P1]. (`flush table` probably keeps chains, so C3's script would not remove it; not yet checked in our image.)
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
| Links: kind, MTU, master, state, VXLAN id/local/remote/port | `ip -n <ns> -d -j link show` | C2 (+ unexpected devices) | `c2/setup_underlay.sh:29-39`, `c2/setup_overlays.sh:47-79` |
| Addresses incl. VTEP `lo` /32 | `ip -n <ns> -j addr show` | C2 | `c2/setup_underlay.sh:35-36,54-55` |
| VTEP routes (all to the peer /32) | `ip -n vtep-a -j route show 10.62.255.2/32`; `ip -n vtep-b -j route show 10.62.255.1/32` | C2 | `c2/setup_underlay.sh:65-69` |
| Router routes | `ip -n <r> -j route show 10.62.255.1/32`; `ip -n <r> -j route show 10.62.255.2/32` | C2 | `c2/setup_underlay.sh:58-61` |
| Forwarding | `ip netns exec <r> sysctl -n net.ipv4.ip_forward` | C2 | `c2/setup_underlay.sh:50-51` |
| Host interface / address | `ip -n <host> -d -j link show <if>`; `ip -n <host> -j addr show dev <if>` | C2 | `c2/setup_overlays.sh:44-45,54-55` |
| nft tables present | `ip netns exec <vtep> nft list tables` | C3 (+ unexpected tables) | `c3/way2-openflow/apply.sh:14-15` |
| nft underlay table (rules and chains) | `ip netns exec <vtep> nft -s list table inet c3_underlay` | C3 (+ unexpected chains) | `c4/build/nft/<vtep>.c3_underlay.nft` |
| OVS daemons | `ovs-appctl -t ovsdb-server version`; `ovs-appctl -t ovs-vswitchd version` | C3 | `apply.sh:52-62` |
| OVS bridge, fail mode, controller, datapath | `ovs-vsctl --timeout=2 list-br`; `get-fail-mode ovs-iot`; `get-controller ovs-iot`; `get bridge ovs-iot datapath_type` | C3 | `apply.sh:65-66` |
| OVS ports | `ovs-vsctl --timeout=2 list-ports ovs-iot` | C3 (+ unexpected ports) | `apply.sh:67-70` |
| Flows | `ovs-ofctl -O OpenFlow13 diff-flows ovs-iot /workspace/c4/build/ovs-iot.flows` (and `dump-flows` for the printout) | C3 | `c4/build/ovs-iot.flows` |
| `ovs-iot` up | `ip -n <vtep> -j link show ovs-iot` | C3 | `apply.sh:71` |
| TX offload | `ip netns exec iot-a ethtool -k iot-a0`; `ip netns exec iot-b ethtool -k iot-b0` | C3 | `apply.sh:72-76` [decided Q11] |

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
| VXLAN id/local/remote change | delete and re-create (not verified that these cannot change in place); `vx-iot` also schedules C3's script | - |
| MTU, master, up | `ip -n <ns> link set <if> mtu 1450 master <br>`; `ip -n <ns> link set <if> up` (IoT ports: no `master`) | `c2/setup_overlays.sh:54-61,75-79` |

### 6.3 C3 area: one call

Which call depends on `C3_POLICY_ENV_SUPPORTED` in `c4/constants.py` [decided P3; **T1 to confirm**]. It starts as
`False` (true today: `POLICY_ENV` appears nowhere in `c3/`) and is flipped in its own commit when C3 merges
`c4/proposals/c3-policy-env-override.diff`.

- `True`:

  ```sh
  . /workspace/c4/build/apply.env                     # STATEFUL=1
  POLICY_ENV=/workspace/c4/build/policy.env STATEFUL=$STATEFUL sh c3/way2-openflow/apply.sh
  ```

- `False` [decided N3]: if the rendered `policy.env` values equal `c3/policy.env`'s values (the same value comparison as
  T1's M2 test, `c4/tests/test_render.sh:54`), APPLY runs `STATEFUL=$STATEFUL sh c3/way2-openflow/apply.sh` as it is.
  If they differ, PLAN refuses: `policy change needs c3-policy-env-override.diff (C3)`.

`c4/tests/test_render_matches_c3.sh` fails if the setting and C3's `apply.sh` disagree about `POLICY_ENV` (setting
`True` but `apply.sh` does not read `POLICY_ENV`, or the other way round) [decided P3].

What C3's script does every time [code]: re-runs Way 1, which flushes and rewrites `inet c3_underlay` in one `nft -f`
batch (**resets the counters**; C5 must know) and creates then deletes `netdev c3_iot` (`way2:14-15`, `way1:16-56`);
starts any OVS daemon that is down (`way2:52-62`); sets `datapath_type`, `fail-mode=secure`, removes the controller, moves
the IoT ports into `ovs-iot`, sets it up, turns TX offload off, and runs `replace-flows` (`way2:65-77`).

**nft safety relies on `nft -f` atomicity** [decided N2]: a batch is one transaction, so a failed batch changes nothing.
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
| `c4/tests/test_render_live.sh` (exists, T1) | rendered `routes` equal the live routes (read-only) | - |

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

Other note: `CLAUDE.md` still says `teras-c2` in "Running things" (not changed; outside this folder).

---

## 12. Not verified (needs a run in the pipeline image)

- That `nft -f` applies a batch as one transaction (relied on; worth showing once).
- That `flush table` keeps chains (and sets), so an extra chain survives C3's script.
- `nft -s list table` output in Alpine 3.20's nftables 1.0, for the comparison.
- `ovs-ofctl -O OpenFlow13 diff-flows` output in OVS 2.17 (which sign is "only in the switch") and that it ignores stats.
- That a VXLAN interface's id/local/remote/dstport cannot change in place.
- JSON field names of `ip -d -j link show` in iproute2 6.9; `ethtool -k` text for TX checksum.
- That OVS userspace-datapath ports show no kernel `master`.

---

## 13. T1 to confirm (no open questions remain)

| Item | Where | State in T1's code today |
|---|---|---|
| `C3_POLICY_ENV_SUPPORTED = False` | `c4/constants.py` | not there yet |
| comparison templates for `ovs-iot.flows` and `nft/<vtep>.c3_underlay.nft` | `c4/constants.py` (or `render.py`) | not there yet; nft/OVS **names** already are (`constants.py:26-36`) |
| RENDER refusals and their wording | `c4/render.py:16-18,62-94` | there (two VTEPs, one restricted tenant, one peer, peer = other VTEP, one host per VTEP) |
| desired-state file layout for addresses, bridges, VXLAN, ports, MTU, `ip_forward` | `c4/render.py` | only `routes` so far |
| `nftables` refused in CHECK | `c4/check.sh` | not there yet |
| stages `plan`, `apply`, `apply --reviewed`, `verify`, `drift`, `test` | `c4/run.sh`, `c4/pipeline.sh` | only `check`, `render` |
| `pipeline.sh` uses `docker exec teras-c4` for network stages | `c4/pipeline.sh` | runs check/render in a throwaway container |

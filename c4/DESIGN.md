# C4 design: a safe change pipeline

Status: **v4, final** (2026-12-06). All questions (v1 Q1-Q32, v2 N1-N14, v3 P1-P3) are answered and built in. No open
questions. Copied into the repo from the review draft (`../c4-design-draft/c4-design.md`, verbatim in commit c1e5600);
the next commit resolved every former "T1 to confirm" item against the C4 code at commit 2115c48 (§13) and added the
M0 probe results (§12, `c4/evidence/runner-probes.txt`). **M3 (PLAN) update**, against the code at commit 84fd72e:
CHECK step 3, the M3 RENDER files, PLAN as built (§5), the real DRIFT lines (§8), and the M3 step 0 probes
(§12, `c4/evidence/plan-inventory.txt`). Each change from the v4 text is marked "M3:". **M4 (APPLY + VERIFY)
update**, against the code at commit 622361b (DaoPhang's M4 approval and answers 1-6): the write commands in the plan
(§5), APPLY (§6) and VERIFY (§7) as built, DRIFT cases undone by APPLY (§8), the route replace probe (§12 probe 10).
Each M4 change is marked "M4:". **M6 (DRIFT) update** (DaoPhang's request after M4): the DRIFT stage as built (§8), the
drift cases 6-14 that run the C2-area write commands live (§6.5, §8), drift case 5's designed result (§8), the
"Drift:" counts line and ADR-009 (report only). Each M6 change is marked "M6:". **M7 (rebuild from a fresh clone)**:
§9, `c4/evidence/pipeline-rebuild.txt`.

Written from `teras-hub-network/`, read-only: branch `c1-c4`, the plan (`docs/plan/C1-C4-Task-Breakdown.md` §5),
`CLAUDE.md`, `c1/`, `c2/`, `c3/`, `c4/proposals/`, and the C4 code (`c4/run.sh`, `pipeline.sh`, `bootstrap.sh`,
`check.sh`, `render.py`, `constants.py`, `tests/`). No Docker was run for the draft. The M0 probes (§12) have since
tested the tool behaviour it relies on. M3 and M4 ran PLAN, APPLY and VERIFY on the live network (`c4/evidence/`);
M6 built DRIFT (`run.sh drift`, §8).

Tags:

- **[code]**: from the C1/C2/C3 code (file:line given).
- **[T1]**: from the C4 code built so far (M0-M3; "T1" = the review's Terminal 1 session that wrote it). Line numbers
  checked at commit 2115c48 (M0-M2), 84fd72e (M3) and 622361b (M4).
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
| Documented command | `bash c4/pipeline.sh <stage>` on the host (Git Bash). It runs the committed-intent guard, then `sh c4/run.sh <stage>` in the container: a throwaway one for check/render, `docker exec teras-c4` for plan/apply/verify/drift. | [decided N8], [T1] `pipeline.sh:37-40,58-72` (check/render: `docker run`; plan/apply/verify/drift: `docker exec`, exit 2 if `teras-c4` is not running; M6: drift built) |
| Image | `teras-hub-runner:1` from `c4/runner/Dockerfile`. No Docker socket mounting. | [plan], [T1] |
| Network container | `teras-c4` (override `CONTAINER=`), created by `c4/bootstrap.sh` with label `teras-hub.managed-by=c4-bootstrap`; a container without the label is never removed | [decided], [T1] `bootstrap.sh:11-13,44-55` |
| Container settings | `--privileged --network none`, repo read-only at `/workspace`, only `c4/build/` writable, so no stage can write to `c2/` or `c3/` | [T1] `bootstrap.sh:57-58` |
| Which network | the 10 namespaces inside `teras-c4`; a teammate's `teras-c2` is never touched | [T1] |
| Stages of `run.sh` | `check`, `render`, `plan`, `apply`, `apply --reviewed`, `verify` (built; M4: the last three), `drift` (M6: built); `test` (not built yet) | [T1] `run.sh:6-20,42,77-117` |
| Language, lock | Python; `fcntl.flock` on **`c4/build/.pipeline.lock`** (`c4/lock.py`). M3 (answer 5 and DaoPhang's lock choice, 2026-12-06): every stage that writes `c4/build/` holds it (RENDER, PLAN; M4: APPLY and VERIFY too): `run.sh render|plan|apply|verify` runs the whole stage (CHECK + RENDER + PLAN, and APPLY or VERIFY) under it, so nothing changes `c4/build/` between RENDER and PLAN; `render.py`/`plan.py` started on their own take it themselves. Busy: wait up to 10 s, then exit 2 (M3 answer 3). Moved from `/run/c4-pipeline.lock` (Q27), which the throwaway RENDER container cannot see; a flock on the `c4/build/` bind mount is seen across containers (tested: `test_plan_live.sh` case 3) | [decided Q30, Q27], [T1] `lock.py`, `run.sh:57-70`, `constants.py:89-91` |
| Constants | `c4/constants.py`: VTEP prefix, `ip_forward`, `policy.env` keys and limits, nft/OVS names, TX checksum; M3: C3's flow tables (`C3_FLOWS_STATEFUL`/`C3_FLOWS_STATELESS`), the nft chain, comments and VNI payload, C3's hard-coded values, `C3_POLICY_ENV_SUPPORTED = False`, the lock | [decided Q10, N14, P3], [T1] `constants.py:11-90` |
| Writes | all network writes in one Python module (a REST layer could go in front later; C5 entry point at M8). M4: `c4/apply.py` runs every write; the commands themselves come from PLAN (`plan.json` `writes`, `c3_call`) | [decided Q29], [T1] `apply.py:116-144` |
| IPv6 | M10a (2026-12-12, DaoPhang): **in scope, tenant-only**: the startup and research hosts' IPv6 addresses and `::1/128` on every `lo` (§14). The IPv6 underlay (VTEP loopbacks, link addresses, IPv6 routes, IPv6 forwarding) is M10b, after ADR-011. VXLAN stays on IPv4 | [decided Q31, changed at M10a] |
| Out of scope now | C5/C6 intent fields, scheduled drift (C5 can call `drift` at M8) | [decided Q32, Q23] |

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
| VERIFY | `c4/build/` + live network | pass / fail per check (KNOWN-FAIL until the merge of 2026-12-12) | No, except `test_policy.sh`'s short-lived test devices [code] |
| DRIFT | committed intent + live network | drift report (M6: printed; no `plan.json`) | **No** (report only) [decided Q22] |
| REBUILD | the repository | fresh `teras-c4` and network | Yes |

### Committed-intent guard [decided Q13; T1]

`c4/pipeline.sh` (host) passes `COMMIT` and `INTENT_CLEAN` (`yes`/`no`) [T1] `pipeline.sh:45-51,64-71`; `run.sh` prints
them on every run, `MISSING` when started without the wrapper [T1] `run.sh:73-74`. CHECK, RENDER and PLAN only print
them (M3: PLAN also records them in `plan.json`). **APPLY refuses** (exit 1) if either is missing, `INTENT_CLEAN` is not `yes`, or `INTENT` is not the default intent.
M4: built, `apply.py:47-59`; `run.sh:94` runs it before CHECK (`python3 c4/apply.py --guard-only`), and `apply.py`
checks it again when started on its own; every reason is printed. Tested: `test_apply_rules.py` (each condition, and all
three at once) and `test_apply_live.sh` §3 (refused before CHECK on `INTENT_CLEAN=no`, no `COMMIT`, a test `INTENT`).
`INTENT=<test file>` skips the guard for the other stages. M6: DRIFT uses the same guard, because drift is measured
against the committed intent only (`apply.guard(env, "DRIFT")`, `apply.py:47-59`; `run.sh` runs
`python3 c4/drift.py --guard-only` before CHECK): refused with exit 1, `DRIFT REFUSED (exit 1): committed-intent guard`.

---

## 3. CHECK

**Meets "bad intent is rejected".**

- Three steps, stopping at the first failure [T1] `check.sh:33-35`: 1/3 `c1/validate.py` (YANG via yanglint), 2/3
  `c1/semantic_check.py`, 3/3 `c4/check_support.py` (M3). Evidence: `c4/evidence/pipeline-bad-intent.txt`.
- C4 rule, step 3/3 (M3, built): `access-policy.implementation: nftables` is refused with
  `C4 RULE [openflow-only]: access-policy/implementation is nftables: only openflow (C3 Way 2) is supported until the
  lecturer answers (design Q7)` [decided Q7]; PLAN refuses it too (`implementation nftables not supported`, for an
  intent that reaches PLAN without CHECK). The YANG module still accepts `nftables`; RENDER passes the value on as
  `IMPLEMENTATION=` in `apply.env` [T1] `render.py:133-138`. Tested: `c4/tests/test_check.sh` test 6.
- No `ip`, `nft` or `ovs-*` command; no network, no credentials [T1] `check.sh:4`.
- Demo: `INTENT=c1/tests/bad-fail-mode-standalone.yaml bash c4/pipeline.sh check` [T1] `pipeline.sh:10`.

---

## 4. RENDER

Turns the intent into the desired state. Writes only `c4/build/` [plan].

| Output | Content | Used by | Tag |
|---|---|---|---|
| `policy.env` | the 7 keys of `c3/policy.env`, same names and value format | C3's script (via `POLICY_ENV` once supported) and the value check in §6.3 | [decided Q17], [T1] `render.py:109-130`; equal to `c3/policy.env`'s values: `c4/tests/test_render.sh:55` |
| `apply.env` | `IMPLEMENTATION=openflow` (from `access-policy/implementation`, default `openflow`) and `STATEFUL=1` (from `access-policy/stateful`, default `true`) | APPLY: `STATEFUL` is passed to C3's script; `IMPLEMENTATION` lets APPLY refuse anything but `openflow` without reading the intent | [decided; IMPLEMENTATION added 2026-12-06], [T1] `render.py:133-138` |
| `routes` | VTEP and router routes, one per line: `<namespace> <destination> via <gateway> [metric <n>]` | PLAN, APPLY (C2 area) | [T1] `render.py:154-169,315-320`; equal to C2's 8 route lines: `test_render.sh`; checked live by [T1] `c4/tests/test_render_live.sh` |
| `desired-state.json` (M3, built) | one JSON document: `namespaces`; `links` (every interface PLAN checks: `lo`, veths, bridges, VXLAN with `{id, local, remote, port}`, VTEP ports, host interfaces, each with kind, MTU, master, in its namespace; the restricted tenant's ports and VXLAN have master `null` under openflow); `addresses` (incl. `127.0.0.1/8` on every `lo` and the VTEP /32); `sysctls` (`net.ipv4.ip_forward=1` on the path routers); `c3` (implementation, C3's hard-coded values, per-VTEP OVS bridge/fail mode/datapath/controller/ports, TX checksum, the names of the two comparison files) | PLAN (APPLY at M4) | [decided Q17], [T1] `render.py:188-264` |
| `ovs-iot.flows` (M3, built) | the flow table C3's script writes (`c3/way2-openflow/apply.sh:21-43`), from `C3_FLOWS_STATEFUL` or `C3_FLOWS_STATELESS` in `constants.py` and the TCP ports in `policy.env` | **PLAN only (comparison)** | [decided N1], [T1] `render.py:267-276` |
| `nft/<vtep>.c3_underlay.json` (`vtep-a`, `vtep-b`; M3, built) | the `inet c3_underlay` table C3's script writes (`c3/way1-nftables/apply.sh:19-28`), **as `nft -j -s list table` prints it, without `handle` fields** (M3: JSON, decided M3 answer 2; the v4 text had `.nft` text files) | **PLAN only (comparison)** | [decided N1], [T1] `render.py:279-305` |
| `plan.json` | written by `plan` (not RENDER), only when PLAN refuses nothing | `apply --reviewed` | [decided P2], [T1] `plan.py:621-642` |

**Comparison-only files** [decided N1]: APPLY never writes from `ovs-iot.flows` or `nft/*.json`; C3's script writes the C3
area. `c4/tests/test_render_matches_c3.sh` (M3, built) shows that the live flows and nft rules that C3's script wrote
in `teras-c4` equal these files: `diff-flows` exit 0 and equal JSON on both VTEPs (evidence
`c4/evidence/render-matches-c3.txt`) [decided N13]. If C3 adds a print-only mode, switch to it and drop our copy.

**RENDER refuses** (exit 1, nothing written, printed as `RENDER REFUSED: <reason>. Nothing was written.`)
[decided Q8, Q9; T1 `render.py:20-30` (rules), `:65-177` (checks), `:387-390` (message)]. Built, with this wording
(`{...}` = filled in from the intent):

| Condition | Message | Where |
|---|---|---|
| not exactly two VTEPs | `exactly 2 VTEPs are supported (policy.env has *_A and *_B keys), the intent has {n}: {names}` | `render.py:70-73` |
| `accept-vxlan-from` without exactly one address | `VTEP {name}: accept-vxlan-from must have exactly one address (C3's nft rule takes one peer), it has {n}: {addresses}` | `render.py:78-79` |
| `accept-vxlan-from` is not the other VTEP's address | `VTEP {name} accepts VXLAN from {peer}, but the other VTEP ({other}) has address {address}: they must agree` | `render.py:81-82` |
| not exactly one restricted tenant | `exactly 1 restricted tenant is supported (policy.env has one set of IOT_* keys), the intent has {n}: {names}` | `render.py:90-92` |
| the restricted tenant is not in the tenant list | `restricted tenant {tenant} is not in tenants/tenant` | `render.py:97` |
| the restricted tenant has not exactly one host on each VTEP | `tenant {tenant} must have exactly one host on VTEP {vtep} (policy.env has one IOT_PORT per VTEP), it has {n}` | `render.py:103-105` |
| a `policy.env` value with characters other than `A-Z a-z 0-9 . _ -` | `policy.env {key}: value {value!r} has characters a shell file cannot hold safely` | `render.py:56,127-128` |
| not exactly one link between a VTEP and a path router | `exactly one link must join {node1} and {node2} to render the route, the intent has {n}` | `render.py:148-150` |
| M3: not exactly one OVS bridge, or it does not carry the restricted tenant | `exactly 1 OVS bridge is supported, for the restricted tenant {tenant} (C3's apply.sh builds one bridge), the intent has {n}: {name (tenant t), ...}` | `render.py:172-179` |

The last four were added in the code beyond the draft's list (the OVS-bridge rule at M3, because C3's script builds
exactly one bridge, `ovs-iot`). The one-host rule applies to the restricted tenant only (it fills
`IOT_PORT_A`/`IOT_PORT_B`), not to every tenant. Unit tests: `c4/tests/test_render_rules.py` (27 cases, incl. one allowed VNI and, since ADR-011 stage 1, a VTEP with IPv6 refused until M10b and a check that the YANG VTEP list still has only name, address (group-ipv4) and accept-vxlan-from; evidence
`c4/evidence/pipeline-render.txt`). "A"/"B" = VTEP names sorted [T1] `render.py:69`. VXLAN `remote` = the other VTEP;
nft peer = `accept-vxlan-from`. An intent rejected by CHECK is refused again inside RENDER (`render.py:389-404`), and
an `OUTDIR` outside `c4/build/` is exit 2 (`render.py:341-344,384-387`).

---

## 5. PLAN

M3: **built** as `c4/plan.py` (comparison, printing, `plan.json`, lock) and `c4/live.py` (the read-only reads), run by
`sh c4/run.sh plan` (CHECK, RENDER, PLAN) inside `teras-c4`, started from the host with `bash c4/pipeline.sh plan`.
On the network bootstrap built: `= 120 resources unchanged`, `Plan: 0 to create, 0 to update, 0 to delete, 0
unexpected.`, exit 0 (`c4/evidence/pipeline-plan.txt`). M10a: 134 resources (+ `::1/128` in the 10 namespaces and the 4
host IPv6 addresses); C2's scripts write no IPv6, so on a freshly bootstrapped network the first PLAN shows the 4 host
IPv6 addresses as `+ create`, and after one `apply` it is empty (C2 writes them itself since 7669948). ADR-011 stage 2:
153 resources (incl. the 2 IoT IPv6 addresses, which C2 writes since d042101). M4: each C2-area change also carries its exact write commands
and a step of the write order, and the plan names the one call of C3's script when one is needed (§5.1 step 7, §6).

### 5.1 How it compares

1. Take the lock (`c4/lock.py`, flock on `c4/build/.pipeline.lock`; held for the whole `run.sh plan` stage, or taken by
   `plan.py` itself), waiting up to 10 s, else `another pipeline run holds c4/build/.pipeline.lock; waited 10 s (exit 2,
   could not run)` [decided Q27, M3 answers 3 and 5].
2. Read live state (§5.2, read-only) [T1] `live.py:178-202`.
3. Normalise: drop counters, stats, flow `duration`/`idle_age`, ifindexes, MACs.
   - nft: **JSON** (M3, decided M3 answer 2): `nft -j -s list table inet c3_underlay`, without the `metainfo` object and
     without every `handle` field [T1] `live.py:116-126`, compared with `nft/<vtep>.c3_underlay.json`. [probe 1] JSON
     has decimal VNIs, `"prio": 0`, `"policy": "accept"` and `"counter": null`, so no hex or `priority filter`
     normalisation is needed (text `nft -s` would print `{ 0x3e9, 0x3ea, 0x3eb }` and `priority filter`,
     [code] `c3/evidence/way1-rules-vtep-a.txt:3,5`).
   - Flows: `ovs-ofctl -O OpenFlow13 diff-flows ovs-iot c4/build/ovs-iot.flows`.
     [probe 2] `diff-flows` needs a file in `--no-stats` form (one flow per line, no header); C3's
     `table=...,actions=...` syntax is accepted (M3: shown by `test_render_matches_c3.sh`, exit 0 on both VTEPs).
     Exit 0 = equal, **exit 2 = different** (not an error), any other exit = could not compare (PLAN exit 2)
     [T1] `live.py:161-165`. With `diff-flows ovs-iot <file>`: `-` = in the switch only (extra flow, `- delete`),
     `+` = in the file only (missing flow, `+ create`). OVS prints flows in its own form (`ct_state=+new+trk`, no
     `table=0`), so plan lines show that form.
4. Compare by key [T1] `plan.py:104-480`:
   - missing -> `+ create`; different -> `~ update` (a route metric change on the same gateway is one `~ update`
     [decided Q6]; a VXLAN `id`/`local`/`remote`/`port` change is one `~ update ... (delete and re-create)`).
   - **Deleted only if owned by name** [decided N5]: routes to a VTEP /32 in the VTEP and router namespaces
     -> `- delete`; and (M3, decided M3 answer 2) **addresses on the interfaces the intent names** (veths, bridges,
     VXLAN interfaces, VTEP ports, host interfaces): an extra address there -> `- delete address`. On `lo` (M4 check,
     M4 answer on lo) C4 owns `127.0.0.1/8` in every namespace and, in each VTEP, the VTEP /32 that C2 puts on `lo`
     (`c2/setup_underlay.sh:54-55`; RENDER writes both into `desired-state.json`, `render.py:209-211`); a missing one
     -> `+ create address`. Any other address on `lo`, or on an interface not in the intent, stays `! unexpected`.
     (VXLAN interfaces and bridges named in the intent are only deleted to re-create them.)
     M10a: IPv6 addresses follow the same rules (`::1/128` is owned on `lo` like `127.0.0.1/8`; an extra IPv6
     address on a host is `- delete`). Link-local `fe80::` addresses are not read (§5.2). Each address is
     its own key, so an IPv6 create or delete is one `ip addr replace|del` of that address and never touches an IPv4
     address or a route.
   - **C3 area, removed by C3's script** [decided N4]: extra flows -> `- delete flow ... [C3 area]` (`replace-flows`,
     `c3/way2-openflow/apply.sh:77`); extra rules in chain `input` -> `- delete nft-rule ... [C3 area]` (`flush
     table`, `c3/way1-nftables/apply.sh:18`); the Way 1 leftover `netdev c3_iot` -> `- delete nft-table ... [C3 area]`
     (`c3/way2-openflow/apply.sh:15`). A missing rule is `+ create nft-rule`, a changed rule is one `+ create` and
     one `- delete`, printed next to each other (M3: rules have no key but their content; accepted, M3 answer 4: paired
     by comment, then in order), and the same rules in another order is
     `~ update nft-chain ... rule order differs`. Rules are labelled by their comment.
   - **Extra chain in `c3_underlay`** -> `! unexpected nft-chain`, never deleted; VERIFY fails until it is removed by hand
     [decided P1]. M3 step 0 verified that `flush table` keeps such a chain (it empties it), so C3's script would not
     remove it (§12).
   - **Extra `ovs-iot` ports** -> `! unexpected`, never deleted [decided N4].
   - **Any other device or object** not in the intent (`badvni`, `rogue`, unknown nft tables, other OVS bridges, other
     namespaces, non-kernel routes in the other namespaces) -> `! unexpected`, report only [decided N5]. The userspace
     datapath's tun devices `ovs-netdev` and `ovs-iot` in each VTEP are expected (`constants.py:39`).
5. **Refusals** (exit 1, nothing applied, no `plan.json`). PLAN prints the plan, then **every** reason that applies
   [decided N11, M3 answer 5] [T1] `plan.py:104-132,471-476,616-620`:
   - `needs rebuild`: a namespace in the intent is missing from the network, or a veth/host interface is missing or has
     another kind [decided Q3]; or (M3, decided M3 answer 3) a planned create looks like a rename of an unexpected
     device: `<kind> <ns>/<new> looks like a rename of <old>: needs rebuild (...)`. Identity: a VXLAN interface by its
     VNI, a bridge by its member ports (the same non-empty set). Creating it would fail (a VXLAN with the old VNI clashes
     with the old device), so PLAN refuses; the plan still shows the `+ create` and the `! unexpected` lines
     [T1] `plan.py:200-221`.
   - `not supported by C3's apply.sh; needs a C3 change`: the intent changes `vxlan-dstport`, the OVS bridge name,
     building-iot's `vxlan-interface`, or the IoT host names or interface names [decided Q1].
   - `policy change needs c3-policy-env-override.diff (C3)`: a C3-area change is needed (or `vx-iot` is re-created,
     N12), `C3_POLICY_ENV_SUPPORTED` is `False` (it is `True` since C3 merged the diff, 2c179df; this refusal is then
     never given), and the rendered `policy.env` values differ from `c3/policy.env`'s; the
     message names each differing key with both values [decided N3, P3] (§6.3).
   - `implementation nftables not supported` [decided Q7].
6. Order: C2-area lines before C3-area lines, unexpected objects last in each [T1] `plan.py:479`. M4: this is the
   print order only; APPLY's write order is the step each command gets (§6.1).
7. M4 (DaoPhang's M4 answer 1): **write commands**. Each C2-area change gets its exact argv lists (§6.2) and a step
   (`constants.APPLY_STEPS`, §6.1) [T1] `plan.py:83-101` (helpers) and the compare functions; C3-area changes get none
   (one call of C3's script covers them, §6.3) and unexpected objects get none (never touched). PLAN prints each command
   under its line (`      $ ...`) and, when needed, `  C3 area: one call of C3's script, after every C2 command`.
   A route delete gets no command when a `route replace` for the same destination writes the same metric, because that
   replace already removes it (§6.2, §12 probe 10; the paths-swapped plan needs this).

Exit [decided N6]: 0 nothing to do; 3 changes pending or unexpected objects; 1 refused; 2 could not run (missing build
file, lock busy, a read failed, a crash).

`c4/build/plan.json` (written only when nothing is refused; a refused run removes an old one) [T1] `plan.py:621-642`:
`intent`, `commit`, `intent_clean`, `build_sha256` (SHA-256 of every file RENDER wrote), `actions` (op, kind, key, detail,
area; M4: `commands`, `step`), `unexpected`, `unchanged`, `calls_c3_apply`; M4: `writes` (every C2 command in write
order, each with its action) and `c3_call` (`{"env": {"STATEFUL": ...}, "argv": ["sh", "c3/way2-openflow/apply.sh"]}`
or `null`). `apply --reviewed` compares with it (M4: built, §6.1) [decided P2].

### 5.2 The exact read-only commands PLAN uses

All inside `teras-c4`. `live.py` runs only commands on its read-only list and raises an error for anything else
[T1] `live.py:23-61`; `--show-commands` prints every command run (listed in `c4/evidence/pipeline-plan.txt`). OVS commands
have `OVS_RUNDIR=/var/run/c3-ovs/<vtep>` set [code] `apply.sh:49`; `ovs-vsctl` has `--timeout=2` [code] `remove.sh:8`.
M3: PLAN reads whole tables per namespace and filters in Python, instead of the per-prefix and per-device commands in
the v4 text.

| What | Command (as built) | Where | Area | Desired value from |
|---|---|---|---|---|
| Namespaces | `ip netns list` | once | (rebuild check, unexpected namespaces) | `desired-state.json` `namespaces` |
| Links: kind, MTU, master, up, VXLAN id/local/remote/port | `ip -n <ns> -d -j link show` [probe 4]: kind = `linkinfo.info_kind`; VXLAN fields in `linkinfo.info_data` (`port` = dstport); a veth shows as `veth`, `lo` as `loopback`. Also gives `ovs-iot` up | every namespace | C2 (+ unexpected devices); C3 for the OVS ports' master and `ovs-iot` up | `desired-state.json` `links` |
| Addresses (IPv4) incl. VTEP `lo` /32 | `ip -n <ns> -4 -j addr show` | every namespace | C2 (+ unexpected addresses) | `desired-state.json` `addresses` |
| Addresses (IPv6, M10a) | `ip -n <ns> -6 -j addr show`; scope `link` (`fe80::`, `"protocol": "kernel_ll"`) skipped; `::1/128` (scope `host`) kept; each address rewritten in `c4/ipv6.py`'s form (Python `ipaddress` compressed, lower case), as RENDER writes it; a `tentative` address is listed like any other | every namespace | C4 (+ unexpected addresses) | `desired-state.json` `addresses` |
| Routes | `ip -n <ns> -j route show` (a host route gets `/32` added) | every namespace | C2: VTEP /32 routes in VTEPs and routers; others: unexpected if not `proto kernel` | `routes` |
| Forwarding | `ip netns exec <r> sysctl -n net.ipv4.ip_forward` | r1, r2 | C2 | `desired-state.json` `sysctls` |
| nft tables present | `ip netns exec <vtep> nft -j list tables` | VTEPs | C3 (+ unexpected tables) | `inet c3_underlay` only |
| nft underlay table | `ip netns exec <vtep> nft -j -s list table inet c3_underlay` | VTEPs | C3 (+ unexpected chains) | `nft/<vtep>.c3_underlay.json` |
| OVS daemons | `ovs-appctl -t ovsdb-server version`; `ovs-appctl -t ovs-vswitchd version` (`ovsdb-server` down: the `ovs-vsctl` commands are skipped; `ovs-vswitchd` down: `diff-flows` is skipped) | VTEPs | C3 | running |
| OVS bridge, fail mode, controller, datapath | `ovs-vsctl --timeout=2 list-br`; `get-fail-mode ovs-iot`; `get-controller ovs-iot`; `get bridge ovs-iot datapath_type` | VTEPs | C3 | `desired-state.json` `c3.ovs` |
| OVS ports | `ovs-vsctl --timeout=2 list-ports ovs-iot` | VTEPs | C3 (+ unexpected ports) | `c3.ovs[].ports` |
| Flows | `ovs-ofctl -O OpenFlow13 diff-flows ovs-iot c4/build/ovs-iot.flows`; exit 2 = differences [probe 2] | VTEPs | C3 | `ovs-iot.flows` |
| TX offload | `ip netns exec iot-a ethtool -k iot-a0`; `ip netns exec iot-b ethtool -k iot-b0`; the `tx-checksumming:` line (ethtool 6.7 [probe 5]) | IoT hosts | C3 | `off` [decided Q11] |

Not tracked: the empty `br-iot` under Way 2 [decided Q11] (it is in `links` as a bridge, so it must exist and be up, but
its ports are not checked). PLAN never starts a daemon and never runs a write command: `test_plan_live.sh` takes a
snapshot of the live state before and after and they are identical.

### 5.3 Printed plan [decided Q16 format]

Line format [T1] `plan.py:556-574`: `  <sign> <word, 11 wide> <kind> <key>  <detail>   [C3 area]`; M4: each command
under it as `      $ <command>`. Real output (`c4/evidence/pipeline-plan.txt`, `c4/evidence/plan-hand-changes.txt`):

Paths swapped (r2 primary), from `test_plan_live.sh`, which runs `plan.py` directly on an intent rendered into
`c4/build/test-plan/swapped/` without `COMMIT`, so the header says "test build" (M3 answer 7; `plan.json` records
`"intent": "(test build)"`, `"commit": "MISSING"`):

```
PLAN  test build c4/build/test-plan/swapped/ (no COMMIT/INTENT from c4/pipeline.sh)
  ~ update      route vtep-a 10.62.255.2/32 via 10.62.0.10  metric 200 -> 100 (no route del: the route replace of metric 200 replaces it (same destination and metric))
      $ ip -n vtep-a route replace 10.62.255.2/32 via 10.62.0.10 metric 100
  ~ update      route vtep-a 10.62.255.2/32 via 10.62.0.2  metric 100 -> 200 (no route del: the route replace of metric 100 replaces it (same destination and metric))
      $ ip -n vtep-a route replace 10.62.255.2/32 via 10.62.0.2 metric 200
  ~ update      route vtep-b 10.62.255.1/32 via 10.62.0.13  metric 200 -> 100 (no route del: the route replace of metric 200 replaces it (same destination and metric))
      $ ip -n vtep-b route replace 10.62.255.1/32 via 10.62.0.13 metric 100
  ~ update      route vtep-b 10.62.255.1/32 via 10.62.0.5  metric 100 -> 200 (no route del: the route replace of metric 100 replaces it (same destination and metric))
      $ ip -n vtep-b route replace 10.62.255.1/32 via 10.62.0.5 metric 200
  = 116 resources unchanged
Plan: 0 to create, 4 to update, 0 to delete, 0 unexpected.
```

M4: the r2 metric change of the demo (`c4/evidence/pipeline-metric-change.txt`) is the plain case: the old metric is
not written by another replace, so each update is `route replace` with the new metric, then `route del` of the old one.

Hand changes, from `test_plan_drift.sh` (one line each):

```
  - delete      flow vtep-a/ovs-iot  table=1 priority=90,ct_state=+new+trk,tcp,tp_dst=23 actions=ct(commit),NORMAL   [C3 area]
  - delete      route vtep-a 10.62.255.2/32 via 10.62.0.10 metric 50
  + create      nft-rule vtep-a/inet c3_underlay/input  "c3: VXLAN from unknown VTEP"   [C3 area]
  ! unexpected  nft-chain vtep-a/inet c3_underlay/extra  (not managed; not deleted)
```

Then `wrote c4/build/plan.json` and `PLAN: no changes (exit 0).` or `PLAN: changes pending or unexpected objects
(exit 3).`; or, when refused, `PLAN REFUSED (exit 1): <n> reason(s). Nothing will be applied; no plan.json.` and one
`  - <reason>` line each.

---

## 6. APPLY

**Meets "apply" and, with PLAN, "running twice changes nothing".** M4: **built** as `c4/apply.py`, run by
`sh c4/run.sh apply [--reviewed]` (guard, CHECK, RENDER, APPLY) inside `teras-c4`, started from the host with
`bash c4/pipeline.sh apply [--reviewed]`. Evidence: `c4/evidence/pipeline-apply.txt`, `pipeline-metric-change.txt`,
`plan-hand-changes.txt`.

### 6.1 Rules

- **Two forms** [decided P2, replaces the Q16 answer]:
  - `apply`: runs CHECK, RENDER and PLAN itself from the committed intent, prints the plan and applies it. No saved plan
    needed. Bootstrap and the second-run demo use this form.
  - `apply --reviewed`: the same, then compares the new plan with the saved `c4/build/plan.json` (from an earlier
    `plan`); if they differ it refuses (exit 1: "network or intent changed since PLAN, run plan again", with each
    difference). M4: the comparison covers every key of `plan.json` (actions with their commands, `writes`,
    `c3_call`, unexpected objects, `build_sha256`, `commit`, the unchanged count) [T1] `apply.py:62-92`. No saved
    plan: refused (exit 1).
- No provenance file [decided N9]. The write step reads only `c4/build/`.
- Guard (§2), then the lock (`run.sh` holds it for the whole stage, so the plan APPLY runs is the plan it made).
- M4 (DaoPhang's M4 answer 1): APPLY plans again with PLAN's own code (`plan.make_plan`) and runs **exactly**
  `plan.json`'s `writes`, then `c3_call`. It derives nothing (`test_apply_rules.py`: given an edited record it runs
  the edited command) [T1] `apply.py:116-144`.
- Empty plan -> `APPLY: nothing to apply (no write command run).`, exit 0.
- **Write order** (M4, decided in the M4 approval) [T1] `constants.py:101-111`: PLAN gives each C2 command a step, and
  `writes` is sorted by step (stable: the printed order within a step):

  | Step | What | Why |
  |---|---|---|
  | 1 | `sysctl` (forwarding) | |
  | 2 | bridge creates | before the VXLANs and ports that join them |
  | 3 | VXLAN creates and re-creates (`link del` then the create commands, one action) | |
  | 4 | link updates: MTU, master, up | |
  | 5 | address creates | before the routes that use them |
  | 6 | owned address deletes | only after the new addresses are in place |
  | 7 | route creates | |
  | 8 | route updates: add the new route first, then delete the old one [decided Q6] | |
  | 9 | route deletes | |
  | then | C3's script, once | after every C2 command |

  (The approved proposal had VXLAN deletes as their own early step; built as part of each re-create, right before its
  create, at step 3, after bridge creates, because a re-created VXLAN needs its bridge.)
- C3's script runs once, after the C2 commands, if there is any C3-area action; re-creating `vx-iot` (e.g. new VNI)
  also schedules it, so `vx-iot` goes back into `ovs-iot` [decided N12]. The §6.3 rule applies to that call too.
- Unexpected objects: APPLY carries out the planned actions, prints the unexpected objects, and **exits 3**; VERIFY then
  fails on them through its final PLAN [decided N7]. They are never touched (drift case 5, §8).
- Stops at the first failed command, prints what was applied, what failed and what was not applied. No automatic
  rollback [decided Q21] [T1] `apply.py:147-162`. Real output with the fake runner failing at command 2
  (`c4/evidence/pipeline-apply.txt` §1):

  ```
  APPLY FAILED (exit 1) at command 2 of 4: + create address research-a/rs-a0  10.62.10.11/24
    command: ip -n research-a addr replace 10.62.10.11/24 dev rs-a0
    exit: 2
    stderr: RTNETLINK answers: File exists
  Applied (1):
    ip netns exec r2 sysctl -qw net.ipv4.ip_forward=1
  Not applied (2):
    ip -n r1 route replace 10.62.255.1/32 via 10.62.0.1
    STATEFUL=1 sh c3/way2-openflow/apply.sh
  No rollback (design Q21). Fix the cause and run apply again: it plans from the live state, so it carries on from here.
  ```
- M4: at the end APPLY removes `plan.json` (both forms, whenever it got past PLAN: a reviewed plan is applied once),
  writes its whole output to `c4/build/apply.log`, and ends with `next: bash c4/pipeline.sh verify` (DaoPhang's M4
  answer 4) [T1] `apply.py:190-247`.
- `ovs-iot` is never in standalone: C3's script creates it with `fail-mode=secure` in one transaction and adds ports before
  flows, so for that moment IoT traffic is dropped, not let through [code] `apply.sh:65-77`.

### 6.2 C2 area: the commands C4 runs

M4: as built; PLAN writes them into `plan.json` [T1] `plan.py:83-101,135-197,223-311`.

| Action | Command (inside `teras-c4`) | Same as |
|---|---|---|
| route metric change (one `~ update`) | add new first, then delete old [decided Q6]: `ip -n vtep-a route replace 10.62.255.2/32 via 10.62.0.10 metric 250`, then `ip -n vtep-a route del 10.62.255.2/32 via 10.62.0.10 metric 200` (M4: run for real in the demo, `pipeline-metric-change.txt`) | `c2/setup_underlay.sh:63-69` |
| route create / delete (owned: VTEP /32 routes) | `ip -n <ns> route replace <dst> via <gw> [metric <m>]` / `ip -n <ns> route del <dst> via <gw> [metric <m>]` | `c2/setup_underlay.sh:58-69` |
| M4: route del that is not needed | `route replace` keys on destination and metric, not on the gateway [probe 10]: it replaces whatever route that destination has with that metric. So an old route (of an update or a delete) whose metric another `route replace` of the same destination writes gets **no** `route del` (it would fail: `No such process`), and its line says `(no route del: the route replace of metric M replaces it (same destination and metric))`. Paths swapped (§5.3) is the case that needs it | - |
| address | `ip -n <ns> addr replace <a>/<len> dev <if>` / `ip -n <ns> addr del <a>/<len> dev <if>` (M4: owned address deletes, M3 answer 2) | `c2/setup_underlay.sh:35-36,54-55`; `c2/setup_overlays.sh:44-45` |
| forwarding | `ip netns exec <r> sysctl -qw net.ipv4.ip_forward=1` | `c2/setup_underlay.sh:50-51` |
| tenant bridge (named in the intent) | `ip -n <vtep> link add <br> type bridge`; (`link set <br> mtu <m>` if the intent sets one); `ip -n <vtep> link set <br> up` | `c2/setup_overlays.sh:47-52` |
| VXLAN create (named in the intent) | `ip -n vtep-a link add vx-st type vxlan id 1001 local 10.62.255.1 remote 10.62.255.2 dstport 4789`, then `ip -n vtep-a link set vx-st mtu 1450 master br-st`, then `ip -n vtep-a link set vx-st up`. M4: `vx-iot` gets no `master` (it is an OVS port: C3's script adds it to `ovs-iot`, N12) | `c2/setup_overlays.sh:63-79` |
| VXLAN id/local/remote change | `ip -n <vtep> link del <vx>`, then the create commands; `vx-iot` also schedules C3's script. [probe 3] on a throwaway **DOWN** device in namespace `c4-probe`: `id` cannot change in place (`Error: Cannot change VNI.`, exit 2), nor can `dstport` (`Error: Cannot change port.`, exit 2; a dstport change is refused by PLAN anyway, §5.1); `local` and `remote` did change in place (exit 0). Not tested on an UP device or a live tenant interface, so the design keeps delete and re-create for all three | - |
| MTU, master, up | `ip -n <ns> link set <if> mtu 1450`; `ip -n <ns> link set <if> master <br>` (`nomaster` when the intent has none); `ip -n <ns> link set <if> up`. The IoT ports' master is C3's (no command: C3's script moves them into `ovs-iot`) | `c2/setup_overlays.sh:54-61,75-79` |

### 6.3 C3 area: one call

Which call depends on `C3_POLICY_ENV_SUPPORTED` in `c4/constants.py` [decided P3; built, `constants.py:80`, read by PLAN `plan.py:471`]. It is
`True` since 2026-12-12: C3 merged `c4/proposals/c3-policy-env-override.diff` (2c179df on `team-c2-c3-integration`, merged
into `c1-c4` at 3b5e9e0), and 14024da flipped the setting (`test_render_matches_c3.sh` checks that the two agree).
Before that it was `False`, and the `False` branch below was the one used.

M4: PLAN writes the call into `plan.json` as `c3_call` [T1] `plan.py:483-493`, with `STATEFUL` read from
`c4/build/apply.env` as a value (in a clean `env -i sh`, `plan.py:520-530`; APPLY never sources it into its own shell).
No `STATEFUL` in `apply.env`: refused. APPLY runs it from the repo root.

- `True`:

  ```sh
  POLICY_ENV=/workspace/c4/build/policy.env STATEFUL=$STATEFUL sh c3/way2-openflow/apply.sh
  ```

- `False` [decided N3]: if the rendered `policy.env` values equal `c3/policy.env`'s values (the same value comparison as
  M2 test, `c4/tests/test_render.sh:55`; in PLAN `plan.py:520-530`), APPLY runs `STATEFUL=$STATEFUL sh c3/way2-openflow/apply.sh` as it is.
  If they differ, PLAN refuses: `policy change needs c3-policy-env-override.diff (C3)`. M4: APPLY checks the values
  again right before the call [T1] `apply.py:101-113`; if they differ then, it does not run C3's script and stops
  (exit 1, `not run: ...`; `test_apply_rules.py`).

`c4/tests/test_render_matches_c3.sh` fails if the setting and C3's `apply.sh` disagree about `POLICY_ENV` (setting
`True` but `apply.sh` does not read `POLICY_ENV`, or the other way round) [decided P3].

What C3's script does every time [code]: re-runs Way 1, which flushes and rewrites `inet c3_underlay` in one `nft -f`
batch (**resets the counters**; C5 must know) and creates then deletes `netdev c3_iot` (`way2:14-15`, `way1:16-56`);
starts any OVS daemon that is down (`way2:52-62`); sets `datapath_type`, `fail-mode=secure`, removes the controller, moves
the IoT ports into `ovs-iot`, sets it up, turns TX offload off, and runs `replace-flows` (`way2:65-77`). M4: so an
`apply` with nothing to do must not call it; `test_apply_live.sh` shows the nft rule handles unchanged after two
such applies (the script would give the rules new handles and reset their counters).

**nft safety relies on `nft -f` atomicity** [decided N2]: a batch is one transaction, so a failed batch changes nothing
(M3: shown in our image by the step 0 probe, §12: a batch whose last line fails applies none of its lines, also for C3's batch shape).
C4 runs no `nft -c`. (C3's scripts do not run `nft -c` either, `way1:16,36`; suggested to C3, §11.)

### 6.4 Rollback [decided Q28]

`git revert <commit>` then `bash c4/pipeline.sh apply` converges back. After a failure halfway, re-run (converges); test
once. M4 (DaoPhang's M4 answer 2): tested for real by `c4/demo_metric_change.sh`: commit 1 sets r2's metric to 250 and is
applied; commit 2 is `git revert` of commit 1, and one `apply` brings the routes back to 200; VERIFY passes after each
(`c4/evidence/pipeline-metric-change.txt`).

### 6.5 Tests (M4)

| Test | What | Result | Evidence |
|---|---|---|---|
| `c4/tests/test_apply_rules.py` (no network, **fake runner**, M4 answer 5) | the guard; exactly `plan.json`'s commands in order, then C3's script once; stop at the first failure (at command 1, 2, and at C3's script) with the applied / failed / not applied lists; the policy check before C3's script; `--reviewed` equal / another plan / a build file changed / another commit | 19/0 | `pipeline-apply.txt` §1 |
| `c4/tests/test_plan_rules.py` (M4 cases) | the write commands for every kind of action, the write order, `vx-iot` without `master`, the route del that is not needed (wrong gateway, paths swapped), the C3 call and `STATEFUL` | 55/0 in all | `pipeline-plan.txt` §2 |
| `c4/tests/probe_route_replace.sh` (throwaway privileged container, not `teras-c4`) | what `route replace` replaces (§12 probe 10) | A-D as expected | `pipeline-apply.txt` §2 |
| `c4/tests/test_apply_live.sh` (writes nothing to the network) | the second run changes nothing (two applies: nothing to apply, C3's script not called, nft handles unchanged, counters not reset); `--reviewed` without a saved plan, with the same plan, with a stale one; the guard; live state identical before and after | 11/0 | `pipeline-apply.txt` §3 |
| `c4/demo_metric_change.sh` (two real commits) | r2 200 -> 250: two `~ update`, `apply --reviewed`, VERIFY, second apply no changes; then `git revert`, `apply`, VERIFY, second apply no changes | see the evidence | `pipeline-metric-change.txt` |
| `c4/tests/test_plan_drift.sh` | M6: 14 hand changes, each reported by `drift`, then one `apply` (case 5: exit 3, nothing deleted, then a cleanup), then PLAN empty and VERIFY (§8); records every write command each apply ran | see the evidence | `plan-hand-changes.txt` |

**Still missing** (DaoPhang's M4 answer 5): a **live** failure test. Stop-at-the-first-failure is tested only with the
fake runner; making a write command fail on the real network needs either a test hook in APPLY or a hand change
outside `test_plan_drift.sh`, and both are against the current rules.

Not run on the live network at M4 (only in the rules tests): the bridge, VXLAN, address, link and sysctl commands. They
are the same commands as C2's scripts, but no M4 test changes those objects live: the live tests change routes (the
demo, drift case 3) and the C3 area (drift cases 1, 2, 4). M6 (DaoPhang's request after M4): **now run live** by drift
cases 6-10 (§8): bridge create and `master` (case 6), VXLAN create with `mtu` + `master` (case 7), address (case 8),
MTU (case 9), `ip_forward` sysctl (case 10); each one apply, then PLAN empty and VERIFY. M6, second round: cases 11-14
run the rest live: address delete (case 11), `link set up` (case 12), `master` after a hand `nomaster` (case 13), and
VXLAN delete + re-create (`link del`, then the create commands; case 14, a VXLAN re-made by hand with VNI 1099). Still
not run live: the `nomaster` write command itself (PLAN emits it only when an interface the intent gives no master has
one; case 13 runs `master`), and a live failure test (above).

**VXLAN re-create from an intent change was blocked** until C3 accepted `c4/proposals/c3-policy-env-override.diff`
(merged 2026-12-12, 2c179df; the text below describes the time before; now `test_plan_rules.py` case "VNI 1001 -> 1005:
supported" plans it with no refusal).
Changing a tenant's VNI in the intent also changes `ALLOWED_VNIS` (and so the nft VNI rule, a C3-area change), and C3's
script reads only `c3/policy.env`, which still has the old value: PLAN refuses with "policy change needs
c3-policy-env-override.diff (C3)" (N3; `c4/tests/test_plan_rules.py` case "VNI 1001 -> 1005"). So today the VXLAN
re-create path runs only when the live device is wrong and the intent is unchanged (drift case 14). A change of
`local`, `remote` or `vxlan-dstport` is not reachable either: the VTEP addresses are also C3's `VTEP_A_IP`/`VTEP_B_IP`, and C3
hard-codes the port (§5.1 refusals).

---

## 7. VERIFY

Order [decided Q19]: tests first, **PLAN last**, so leftovers fail VERIFY. Exit 0 pass, 1 fail.

M4: **built** as `c4/verify.py`, its own stage (DaoPhang's M4 answer 4): `bash c4/pipeline.sh verify` runs
`sh c4/run.sh verify` in `teras-c4` under the pipeline lock (`test_policy.sh` briefly adds test devices, and no other
stage may write meanwhile): CHECK, RENDER, then the 7 checks below (M10a: 10 checks). Each check prints its command, the command's output,
and `PASS` or `FAIL` with the numbers it read; then a summary. (Until the merge of 2026-12-12 there was also KNOWN-FAIL,
counted as passed, for check 2; see its row.) Exit 2 if it
could not run. VERIFY's PLAN writes no `plan.json` (`plan.make_plan`), so it never replaces a plan saved for
`apply --reviewed` [T1] `verify.py:120-130`. On the network bootstrap built: 6 PASS + 1 KNOWN-FAIL, exit 0, about 27 s
(`c4/evidence/pipeline-verify.txt`). M10a: 9 PASS + 1 KNOWN-FAIL. After the merge of `team-c2-c3-integration`
(2026-12-12): 10 PASS, 0 KNOWN-FAIL.

| # | Check | Command | Pass when | Tag |
|---|---|---|---|---|
| 1 | Policy | `sh c3/tests/test_policy.sh` (with `POLICY_ENV=/workspace/c4/build/policy.env` when `C3_POLICY_ENV_SUPPORTED` is `True`) | `PASS: 7`, `FAIL: 0`, exit 0 | [code] `test_policy.sh:67-70` |
| 2 | Topology | `IOT_BRIDGE_EXPECTED=ovs-iot sh c2/tests/test_topology.sh` (the name is `constants.C3_OVS_BRIDGE`) | every check passes (30), 0 failed, exit 0. Until C2 merged the bridge parameter (8681445, merged 2026-12-12) the test had no such variable, and 28 PASS with exactly `vtep-a: va-iot0 belongs to br-iot` and `vtep-b: vb-iot0 belongs to br-iot` failing was shown as **KNOWN-FAIL**; that entry is removed. | [decided Q18] |
| 3 | Underlay health | `sh c2/tests/check_underlay_health.sh` | 4 `[HEALTHY]`, exit 0 | [code] |
| 4 | Fail mode, both VTEPs | `OVS_RUNDIR=/var/run/c3-ovs/<vtep> ovs-vsctl --timeout=2 get-fail-mode ovs-iot` | `secure` | [plan] |
| 5 | No controller, both VTEPs | `... ovs-vsctl --timeout=2 get-controller ovs-iot` | empty | ADR-003 |
| 6 | OVS running, both VTEPs | `... ovs-appctl -t ovs-vswitchd version` | answers | [plan] |
| 7 | IPv6 DAD finished (M10a) | `ip -n <ns> -6 -j addr show` in every namespace, every 0.5 s | no address `tentative` within `constants.DAD_WAIT_SECONDS` (10 s); a `dadfailed` address fails at once | §14 |
| 8 | IPv6 inside each tenant (M10a) | `sh c4/tests/test_ipv6_tenants.sh`: in each tenant with IPv6, every host pings every other host's IPv6 address | `SUMMARY: PASS n / FAIL 0`, n > 0, exit 0 | §14 |
| 9 | Tenant isolation, IPv4 and IPv6 (M10a) | `sh c4/tests/test_isolation.sh`: for each shared address, tcpdump on the sender's interface reads the echo replies' source MAC | every reply comes from the own tenant's host (its MAC differs from the twin's in the other tenant); `SUMMARY: PASS n / FAIL 0`, n > 0 | §14 |
| 10 | State (last) | PLAN | 0 differences, 0 unexpected | [decided Q19, N7, P1] |

Once C2 applies its diff, check 2 runs with `IOT_BRIDGE_EXPECTED=ovs-iot` and must give 30/30.

Pipeline tests outside VERIFY [decided Q20, N13]:

| Test | What | Evidence |
|---|---|---|
| `c4/tests/test_isolation.sh` (M10a, built; 8/0) | was listed here before it existed. Since M10a it is VERIFY check 9 (above), so not outside VERIFY; startup and research reach only their own host on the shared addresses, IPv4 and IPv6, proven by the replies' source MAC. Before M10a no test showed this, not even for IPv4 (C2's `test_topology.sh` checks the shared addresses exist and that IoT is unreachable) | `c4/evidence/pipeline-verify.txt` |
| `c4/tests/test_failover.sh` | **not built** (corrected at M10a: this table listed it as if it existed, but the file was never created). R1 down -> traffic over R2 is still open in the plan (`docs/plan/C1-C4-Task-Breakdown.md` blocker 4 and row 10: an automated R1-down check, after the failover workflow is agreed with C2 and C5). Until then the only failover record is C2's manual `c2/evidence/r1-link-failure.txt` | - |
| `c4/tests/test_render_matches_c3.sh` (M3, built; 5/0) | the live flows and nft rules C3's script wrote in `teras-c4` equal `ovs-iot.flows` (`diff-flows` exit 0) and `nft/<vtep>.c3_underlay.json` (JSON without handles); fails if `C3_POLICY_ENV_SUPPORTED` and C3's `apply.sh` disagree about `POLICY_ENV` | `c4/evidence/render-matches-c3.txt` |
| `c4/tests/test_render_live.sh` (exists, [T1]) | rendered `routes` equal the live routes (read-only) | `c4/evidence/pipeline-render.txt` |
| `c4/tests/test_plan_rules.py` (M3-M4, built; 55/0; M10a: 69/0; ADR-011 stage 2: 72/0) | PLAN's comparison on data (no network): a perfect live state gives 0 changes; each kind of difference gives its line (incl. owned addresses, the VTEP /32 on `lo`, and a changed nft rule's create/delete pair); each refusal (incl. a VXLAN or bridge rename); M4: the write commands, their order, the C3 call (§6.5); the read-only command list | `c4/evidence/pipeline-plan.txt` |
| `c4/tests/test_plan_live.sh` (M3, built; 8/0) | PLAN on `teras-c4`, read-only: real intent 0 changes; paths swapped = 4 route updates; TCP 23 = 2 flow creates and refused (N3); `nftables` refused; lock held in `teras-c4` = PLAN and `pipeline.sh render` (throwaway container) each exit 2 after 10 s; no container = exit 2; live state identical before and after | `c4/evidence/pipeline-plan.txt` |
| `c4/tests/test_plan_drift.sh` (M3-M6, built) | the 5 hand changes of plan §5.8 are detected (§8); M4: each undone by one `apply`, then PLAN empty and VERIFY; M6: detected by `drift`, plus cases 6-10 (C2-area write commands live); M10a: cases 15 (a host IPv6 address removed) and 16 (an extra IPv6 address), each followed by a second `apply` that must have nothing to apply; after M10a: case 17, VERIFY's DAD wait live (an extra IPv6 address, then `verify.check_dad` at once: it must wait > 0 s, then pass; one `apply` deletes the address) | `c4/evidence/plan-hand-changes.txt` |
| `c4/tests/test_drift_rules.py`, `test_drift_live.sh` (M6) | DRIFT (§8) | `c4/evidence/pipeline-drift.txt` |
| `c4/tests/test_apply_rules.py`, `test_apply_live.sh`, `probe_route_replace.sh`, `c4/demo_metric_change.sh` (M4) | APPLY (§6.5) | `pipeline-apply.txt`, `pipeline-metric-change.txt` |

---

## 8. DRIFT

**Meets "hand changes are detected".** Report only; correcting = `bash c4/pipeline.sh apply` [decided Q22; recorded
in [ADR-009](../docs/adr/ADR-009-c4-drift-is-report-only.md) after M6].
`run.sh drift` = CHECK (committed intent) + RENDER + PLAN, never writes. Exit 0 no drift, 3 drift or unexpected objects
[decided N6].

M6: **built** as `c4/drift.py`. `bash c4/pipeline.sh drift` runs `sh c4/run.sh drift` in `teras-c4` (like PLAN) under
the pipeline lock (its RENDER writes `c4/build/`) [T1] `run.sh:110-116`, `pipeline.sh:37-40,58-66`:

1. the committed-intent guard (§2), before CHECK: exit 1 if the intent is not committed, `COMMIT` is missing or
   `INTENT` is a test file;
2. CHECK and RENDER of the committed intent;
3. PLAN's comparison (`plan.make_plan(build, label="DRIFT")`), printed under the header `-- DRIFT:` /
   `DRIFT  intent <file> @ <commit>`: every difference with the commands `apply` would run, and every unexpected object;
   its counts line says `Drift: N to create, N to update, N to delete, N unexpected.` (DaoPhang; PLAN's says `Plan:`);
4. a last line: `DRIFT: none. ... (exit 0)`, or `DRIFT FOUND (exit 3): N difference(s) from the committed intent,
   M unexpected object(s). Report only: nothing was changed, no plan.json was written.`, then the fix
   (`bash c4/pipeline.sh apply`) if there are differences, and the P1 note (remove by hand) if there are unexpected
   objects.

It writes **no `plan.json`** and leaves a saved one byte for byte as it was, so a plan saved for `apply --reviewed` is
never replaced by DRIFT. Exit codes as designed (N6): 0 no drift; 3 drift or unexpected objects; 1 refused (the guard,
CHECK rejected, RENDER or PLAN refused); 2 could not run (no container, lock busy for 10 s, a read failed).
Tests: `c4/tests/test_drift_rules.py` (no network, a fake comparison: the guard in DRIFT's words, every exit code, the
report text, the `DRIFT` header, no `plan.json`) and `c4/tests/test_drift_live.sh` (writes nothing: no drift = exit 0,
no `plan.json`, a saved one kept, the guard 3 ways, no container and lock busy = exit 2, live state identical);
evidence `c4/evidence/pipeline-drift.txt`. The hand changes it detects are in `test_plan_drift.sh` (below), because
that is the only test allowed to change `teras-c4` by hand.

| Hand change (plan §5.8; M6: cases 6-14 added) | Seen by | Line PLAN prints (M3: real, `c4/tests/test_plan_drift.sh`, evidence `c4/evidence/plan-hand-changes.txt`; M6: the same lines from `drift`) | Fixed by one `apply` through (M4: real, same test) |
|---|---|---|---|
| `OVS_RUNDIR=/var/run/c3-ovs/vtep-b ovs-vsctl set-fail-mode ovs-iot standalone` | `get-fail-mode`, `diff-flows` | **17 lines, not one** (M3 finding, below; 10 lines with C3's 8 flows at M3, 17 since ADR-011 stage 1): `~ update ovs-bridge vtep-b/ovs-iot  fail-mode standalone -> secure   [C3 area]`, a `+ create flow vtep-b/ovs-iot ...` for each of C3's 15 flows, and `- delete flow vtep-b/ovs-iot  priority=0 actions=NORMAL   [C3 area]` | C3's script (fail mode and `replace-flows`): M4, one apply, 0 C2 commands, PLAN empty |
| add a telnet flow | `diff-flows` vs `ovs-iot.flows` | `- delete flow vtep-a/ovs-iot  table=1 priority=90,ct_state=+new+trk,tcp,tp_dst=23 actions=ct(commit),NORMAL   [C3 area]` | C3's script (`replace-flows`): M4, one apply, 0 C2 commands, PLAN empty |
| `ip -n vtep-a route replace 10.62.255.2/32 via 10.62.0.10 metric 50` | `route show` | `- delete route vtep-a 10.62.255.2/32 via 10.62.0.10 metric 50` | C4 (`route del`): M4, one apply, 1 C2 command, C3's script not called, PLAN empty |
| delete the VTEP peer rule | `nft -j -s list table` vs `nft/vtep-a.c3_underlay.json` | `+ create nft-rule vtep-a/inet c3_underlay/input  "c3: VXLAN from unknown VTEP"   [C3 area]` (M3: the v4 text had `~ update nft ...`) | C3's script (flush + rewrite): M4, one apply, 0 C2 commands, PLAN empty |
| add a chain to `c3_underlay` | `nft -j -s list table` | `! unexpected nft-chain vtep-a/inet c3_underlay/extra  (not managed; not deleted)` | not fixed: remove by hand (P1). M6: the test asserts the designed result: apply runs nothing, exits 3, lists the chain as unexpected, and the chain is still there; then the test removes it as **cleanup** (`nft delete chain`, the designed way), not as a fallback |
| M6 case 6: `ip -n vtep-a link del br-st` | `ip -d -j link` | `+ create bridge vtep-a/br-st`, `~ update link vtep-a/va-st0  master none -> br-st`, `~ update link vtep-a/vx-st  master none -> br-st` | C4, 4 commands: `ip -n vtep-a link add br-st type bridge`, `ip -n vtep-a link set br-st up` (step 2), `ip -n vtep-a link set va-st0 master br-st`, `ip -n vtep-a link set vx-st master br-st` (step 4) |
| M6 case 7: `ip -n vtep-a link del vx-st` | `ip -d -j link` | `+ create vxlan vtep-a/vx-st  id 1001 local 10.62.255.1 remote 10.62.255.2 dstport 4789 mtu 1450` | C4, 3 commands (step 3): `ip -n vtep-a link add vx-st type vxlan id 1001 local 10.62.255.1 remote 10.62.255.2 dstport 4789`, `ip -n vtep-a link set vx-st mtu 1450 master br-st`, `ip -n vtep-a link set vx-st up` |
| M6 case 8: `ip -n startup-a addr del 10.62.10.11/24 dev st-a0` | `ip -j addr` | `+ create address startup-a/st-a0  10.62.10.11/24` | C4, 1 command (step 5): `ip -n startup-a addr replace 10.62.10.11/24 dev st-a0` |
| M6 case 9: `ip -n research-a link set rs-a0 mtu 1400` | `ip -d -j link` | `~ update link research-a/rs-a0  mtu 1400 -> 1450` | C4, 1 command (step 4): `ip -n research-a link set rs-a0 mtu 1450` |
| M6 case 10: `ip netns exec r1 sysctl -qw net.ipv4.ip_forward=0` | `sysctl` | `~ update sysctl r1 net.ipv4.ip_forward  0 -> 1` | C4, 1 command (step 1): `ip netns exec r1 sysctl -qw net.ipv4.ip_forward=1` |
| M6 case 11: `ip -n startup-a addr add 10.62.10.99/24 dev st-a0` | `ip -j addr` | `- delete address startup-a/st-a0  10.62.10.99/24` | C4, 1 command (step 6): `ip -n startup-a addr del 10.62.10.99/24 dev st-a0` |
| M6 case 12: `ip -n vtep-a link set vx-st down` | `ip -d -j link` | `~ update link vtep-a/vx-st  down -> up` | C4, 1 command (step 4): `ip -n vtep-a link set vx-st up` |
| M6 case 13: `ip -n vtep-a link set va-st0 nomaster` | `ip -d -j link` | `~ update link vtep-a/va-st0  master none -> br-st` | C4, 1 command (step 4): `ip -n vtep-a link set va-st0 master br-st` |
| M6 case 14: `vx-st` deleted and re-made by hand with VNI 1099 (DaoPhang asked for 1002; the kernel refuses a second VXLAN with `vx-rs`'s VNI 1002 on the same local address and port, "A VXLAN device with the specified VNI already exists", tested in a throwaway container; DaoPhang chose 1099) | `ip -d -j link` | `~ update vxlan vtep-a/vx-st  id 1099 -> 1001 (delete and re-create)` | C4, 4 commands (step 3): `ip -n vtep-a link del vx-st`, `ip -n vtep-a link add vx-st type vxlan id 1001 local 10.62.255.1 remote 10.62.255.2 dstport 4789`, `ip -n vtep-a link set vx-st mtu 1450 master br-st`, `ip -n vtep-a link set vx-st up` |

M4 (DaoPhang's M4 answer 6): `c4/tests/test_plan_drift.sh` makes each hand change, runs PLAN (exit 3 with exactly the
lines above), then undoes it with **one** `bash c4/pipeline.sh apply`; PLAN must then be empty and `bash c4/pipeline.sh
verify` must pass. The change's reverse command, then `bash c4/bootstrap.sh`, are fallbacks, used only if PLAN is not
empty after the apply. It records what each apply ran (`c4/evidence/plan-hand-changes.txt`): cases 1, 2 and 4 needed
C3's script and no C2 command; case 3 needed one C2-area command (`ip -n vtep-a route del 10.62.255.2/32 via 10.62.0.10
metric 50`) and not C3's script; case 5 needed neither and cannot be fixed by `apply` (P1), so its reverse command ran,
as the test expects. VERIFY passed after every case. M6: each hand change is reported by `bash c4/pipeline.sh drift`
(exit 3, exactly the lines above, `DRIFT FOUND (exit 3)`) before the apply; cases 6-14 needed only C2-area commands
(the commands in the table, no C3 call); case 5 is checked for its designed result and then cleaned up (not a fallback).
The test prints, per case, every write command the apply ran. It is the only thing allowed to change `teras-c4` by hand
(CLAUDE.md); a trap runs every pending reverse command if it stops early. (M3: detection only; each case was undone by
its reverse command, case 1 by C3's script.)

**M3 finding, fail mode standalone.** Seen in `teras-c4` and also in C3's own evidence
(`c3/evidence/fail-way2-standalone-flows.txt`): `set-fail-mode ovs-iot standalone` makes OVS replace C3's 8 flows with
its own `priority=0 actions=NORMAL`, and the reverse command `set-fail-mode ovs-iot secure` removes that flow but does
**not** bring C3's flows back (the bridge is then secure with no flows: all IoT traffic dropped). So PLAN shows the fail
mode and the flow table, and after the reverse command still shows the 8 missing flows. The test runs this case last,
checks exactly that, then undoes it with C3's own `STATEFUL=1 sh c3/way2-openflow/apply.sh` (DaoPhang's answer; it also
resets the nft counters) and requires an empty PLAN, else the bootstrap fallback runs. M4: one `apply` fixes it: PLAN
names C3's script as the only write, which sets `fail-mode=secure` and runs `replace-flows`; PLAN is empty afterwards.

---

## 9. REBUILD [decided Q25, Q26]

`bash c4/bootstrap.sh` (host, Git Bash) [T1]: build the image; remove `teras-c4` only if labelled, else stop; `docker run`
(privileged, `--network none`, repo read-only, `c4/build/` writable); inside: C2's `setup_underlay.sh` and
`setup_overlays.sh`, then `STATEFUL=1 sh c3/way2-openflow/apply.sh`. Then plain `bash c4/pipeline.sh apply` (no saved plan
needed, P2) converges -> 37 tests, 0 differences (35 + 2 KNOWN-FAIL before the merge of 2026-12-12).

M7 (DaoPhang's M7 answers): the README's steps are `c4/README.md` "Rebuild from a fresh clone": `git clone <GitHub>`
(`--branch c1-c4` until the merge to `main` on 2026-12-21), `bash c4/bootstrap.sh`, `bash c4/pipeline.sh apply`, `verify`, `drift`, and `apply` again.
`c4/rebuild_from_clone.sh` runs exactly those in a new clone from GitHub (a temp folder whose path has a space), with
`CONTAINER=teras-c4-rebuild` exported (the README's way to keep an existing `teras-c4`), on this machine's Docker with
the image built from the clone (cached layers allowed: option (a)). It passes when the clone is at the pushed commit,
bootstrap is OK, the first apply ends normally, VERIFY passes, DRIFT is none, the second apply has nothing to apply, and
the clone has no changed or new files. A `docker build --no-cache` of the clone's `c4/runner` is recorded as a **probe**
in its own section: it shows whether the pinned packages still download, but does not decide M7. After the evidence is
saved, the script removes `teras-c4-rebuild` (only with bootstrap's label) and the clone folder; `teras-c4` is kept.
Evidence: `c4/evidence/pipeline-rebuild.txt`. The root README has no rebuild section (there is no root README yet):
the suggested section is `c4/proposals/root-readme-rebuild.md`, for DaoPhang to send to the group.

---

## 10. How each brief requirement is met

| Brief requirement | Stage(s) | How | Evidence [plan] §5.12 | Demo |
|---|---|---|---|---|
| check -> plan -> apply -> verify | all | §3-§7 | M4: `c4/evidence/pipeline-metric-change.txt` (a real change: r2 200 -> 250 and its `git revert`), `pipeline-apply.txt`, `pipeline-verify.txt` | `bash c4/pipeline.sh plan`, then `bash c4/pipeline.sh apply --reviewed`, then `bash c4/pipeline.sh verify` |
| Running twice changes nothing | PLAN + APPLY | second plain `apply` re-plans: empty -> no write, C3's script not called, so the nft rule handles stay the same and the counters keep growing (M4: OVS flow `duration` proves nothing here, because C3's `replace-flows` keeps unchanged flows) | M4: `c4/evidence/pipeline-apply.txt` §3, `pipeline-metric-change.txt` §3 and §5 | `bash c4/pipeline.sh apply` twice |
| Hand changes detected | DRIFT | §8 (M4: fixed by one `apply`; M6: detected by the `drift` stage) | `c4/evidence/plan-hand-changes.txt` (each hand change: `drift`, `apply`, VERIFY), `c4/evidence/pipeline-drift.txt` (the stage itself) | hand change, then `bash c4/pipeline.sh drift`, then `bash c4/pipeline.sh apply`, then `verify` |
| Bad intent rejected | CHECK | §3; PLAN's live read identical before and after | `c4/evidence/pipeline-bad-intent.txt` | `INTENT=c1/tests/bad-fail-mode-standalone.yaml bash c4/pipeline.sh check` |
| Rebuild from the repository | REBUILD | §9 (M7: `c4/rebuild_from_clone.sh`, the README's steps in a fresh clone from GitHub) | `c4/evidence/pipeline-rebuild.txt` | fresh clone, `bash c4/bootstrap.sh`, `bash c4/pipeline.sh apply`, `verify`, `drift` |
| Changes through an API; Step 3 curveball (leaked token) | API + all stages | §15: the network API runs the stages for token holders; tokens expire, are scoped by role, revoked through the intent and audited (ADR-012) | `c4/tests/test_api_rules.py`, `test_api_live.sh`, `test_plan_drift.sh` case 18; `c4/evidence/curveball-leaked-token.txt` (the incident replay) | `bash c4/api.sh run netops apply`; a leaked token refused after expiry or revocation |
| C4 ADRs | - | ADR-004: where the pipeline runs and how it starts (incl. the guard); ADR-008: Option C; ADR-009: drift is report only (M6); ADR-012: the network API (curveball) | `docs/adr/` | [decided N10] |

---

## 11. Suggestions for C3 (to send with the proposals; not changes we make)

1. ~~Apply `c4/proposals/c3-policy-env-override.diff`.~~ Done: C3 merged it (2c179df) and `C3_POLICY_ENV_SUPPORTED` is `True`.
2. Run `nft -c -f` before `nft -f` in `way1-nftables/apply.sh` [decided N2].
3. In the same `nft -f` batch, use `add table inet c3_underlay` + `delete table inet c3_underlay` + `table inet c3_underlay
   { ... }` instead of `flush table`, so a hand-added extra chain is removed too [decided P1]. (M3: `flush table` keeps
   an extra chain, emptied, in our image, §12 probe 8.)
4. A print-only mode (print the flow table and nft batch without applying), so C4 can drop its comparison copy [decided N1].
5. Flow cookies for pipeline-owned flows (`measure/scale.sh` already uses `0xc3` for test flows) [decided Q12].

Other note: resolved. `CLAUDE.md` "Running things" keeps `teras-c2` (teammates still use it for C2/C3) and now also
has the C4 line `bash c4/pipeline.sh <stage>` (container `teras-c4`), added in commit 7d1eb3f.

---

## 12. Tool behaviour: verified by the M0, M3 and M4 probes, and what is still not verified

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

M3 step 0 (DaoPhang's M3 instruction): two more probes (7, 8; probe 9 added after M3 answer 6), in a **throwaway** namespace `c4-probe` inside `teras-c4` with a
throwaway table `inet c4_probe` (the real `c3_underlay` tables are never touched), by `c4/tests/probe_nft_batch.sh`.
Evidence: `c4/evidence/plan-inventory.txt`. Both results **agree** with the design (N2, P1), so neither changes.

| # | Item | Result |
|---|---|---|
| 7 | (a) Is an `nft -f` batch all-or-nothing? (N2) | **Yes.** (a1) `add table`, `add chain`, `add rule`, then a rule in a chain that does not exist: exit 1, and `nft list tables` is empty afterwards (the first three lines were not applied). (a2) the same with `delete table inet c4_probe_missing` as the last line: exit 1, no table. (a3) C3's batch shape (`add table` + `flush table` + `table { chain input {...} }`, `c3/way1-nftables/apply.sh:16-28`) with a failing last line, on a table that already had an "old rule" and an extra chain: exit 1, and the old rule and the extra chain's rule were still there (the flush was not applied). |
| 8 | (b) Does `flush table` keep a chain the rewrite does not mention? (P1) | **Yes, it keeps the chain and empties it.** The same C3-shaped batch without the failing line: exit 0; chain `input` has the new rule, and chain `extra` is still there with no rules. So C3's script would leave a hand-added chain in place (empty), and PLAN reports it as `! unexpected` (§5.1). Sets were not tested (C3's table has none). |
| 9 | One allowed VNI (M3 answer 6): how does `nft -j -s` list C3's `@th,96,24 != { 1001 }`? | As the **plain value** `1001` (text: `!= 0x3e9`), not `{"set": [1001]}`. RENDER wrote a set, so the comparison would have failed; fixed in `render_nft` (a plain value for one VNI). With three VNIs, and with them given out of order (`1003 1001 1002`), nft lists `{"set": [1001, 1002, 1003]}`, sorted, as RENDER writes it. `c4/tests/probe_nft_single_vni.sh` (throwaway namespace `c4-probe`, C3's batch shape, compared with `render_nft`): EQUAL in all three cases after the fix. Evidence: `plan-inventory.txt` section 5. |

M4: one more probe (10), by `c4/tests/probe_route_replace.sh`, in a throwaway namespace inside a **throwaway privileged
container** (`docker run --rm --privileged --network none`), so `teras-c4` is not touched. Evidence:
`c4/evidence/pipeline-apply.txt` §2. It changed PLAN (§6.2): found while writing this section, the paths-swapped plan
would have stopped APPLY at a `route del` of a route the previous `route replace` had already replaced.

| # | Item | Result |
|---|---|---|
| 10 | What does `ip route replace` replace? | The key is **destination + metric**, not the gateway. (A) `replace D via NEW` (no metric) when `D via OLD` exists: one route, via NEW; `route del D via OLD` then fails, `RTNETLINK answers: No such process` (exit 2). (B) `replace D via GW metric 250` when `D via GW metric 200` exists: two routes (200 and 250); `del ... metric 200` leaves 250 (design Q6). (C) `replace D via NEW metric 100` when `D via OLD metric 100` exists: one route, via NEW. (D) paths swapped, with PLAN's exact commands (`replace via r2 metric 100`, `replace via r1 metric 200`, no del): the end state is right; a del of an old route fails. |

Also verified at M3:

- `diff-flows` accepts the rendered `ovs-iot.flows` in C3's `table=0,priority=...,actions=...` syntax: exit 0 against the
  live flows on both VTEPs (`c4/tests/test_render_matches_c3.sh`, `c4/evidence/render-matches-c3.txt`).
- `ip -n <ns> route show <prefix>` matches the prefix exactly (it does not list routes inside a shorter prefix)
  (`c4/evidence/plan-inventory.txt`). PLAN does not depend on it: it reads the whole table (§5.2).
- `ovs-vsctl set-fail-mode ovs-iot standalone` replaces C3's flows with `priority=0 actions=NORMAL`, and `set-fail-mode
  secure` does not bring them back (§8; `c4/evidence/plan-hand-changes.txt`).

Also verified at M4:

- C3's script, called by APPLY, restores everything the five hand changes break except an extra chain (P1), and an
  `apply` with nothing to do leaves the nft rule handles unchanged (`plan-hand-changes.txt`, `pipeline-apply.txt`).

Still not verified:

- That `local`/`remote` can change in place on an UP, live VXLAN interface (probe 3 used a DOWN device). Not needed
  while the design deletes and re-creates.
- M4: a write command failing on the live network (only the fake runner, §6.5), and the bridge, VXLAN, address, link and
  sysctl write commands on the live network (§6.5).

---

## 13. The former "T1 to confirm" items, resolved against the code (commit 2115c48; M3 state at 84fd72e; M4 at 622361b)

No open questions remain. Each item is either **built** (file:line) or **not built yet** (and where it will go). The
"M3" column gives the state after M3, with "M4:" where M4 changed it.

| Item | Where | State at 2115c48 | M3 |
|---|---|---|---|
| RENDER refusals and their wording | `c4/render.py` | **built**: 8 conditions (the draft's 5, plus "restricted tenant not in tenants/tenant", unsafe `policy.env` value, "exactly one link"); `test_render_rules.py` 17/0 | **built**: 9 conditions (+ "exactly 1 OVS bridge"), `render.py:20-30,67-179,405-408`; `test_render_rules.py` 25/0, `test_render.sh` 13/0 |
| `apply.env` content | `c4/render.py:133-138` | **built**: `IMPLEMENTATION=openflow` and `STATEFUL=1` | unchanged |
| `routes` file | `c4/render.py:154-169,315-320` | **built**; equal to C2's 8 route lines and the live routes | unchanged |
| desired-state file for addresses, bridges, VXLAN, ports, MTU, `ip_forward` | `c4/render.py:188-264` | not built yet | **built**: `desired-state.json` (§4) |
| comparison files `ovs-iot.flows` and `nft/<vtep>.c3_underlay.*` | `c4/render.py:267-305`, `c4/constants.py:38-80` | not built yet | **built**; the nft file is JSON, `nft/<vtep>.c3_underlay.json` (M3 answer 2); equal to the live C3 area (`test_render_matches_c3.sh` 5/0) |
| `C3_POLICY_ENV_SUPPORTED` | `c4/constants.py:80` | not built yet | **built**; read by PLAN's N3 refusal (`plan.py:471-476`); `True` since the merge of 2026-12-12 |
| `nftables` refused in CHECK (and PLAN) | `c4/check_support.py`, `c4/check.sh:35`; `plan.py:106-109` | not built yet | **built**: CHECK step 3/3 and PLAN (§3, §5.1) |
| stages `plan`, `apply`, `apply --reviewed`, `verify`, `drift`, `test` | `c4/run.sh:77-117`, `c4/pipeline.sh:37-40` | not built yet | `plan` **built**; M4: `apply`, `apply --reviewed`, `verify` **built** (`apply.py`, `verify.py`); M6: `drift` **built** (`drift.py`); `test` not built yet |
| `pipeline.sh` uses `docker exec teras-c4` for network stages | `c4/pipeline.sh:58-72` | not built yet | **built** for `plan` (M4: and `apply`, `verify`; M6: and `drift`); check/render keep the throwaway `docker run --rm --network none` container |
| pipeline lock | `c4/lock.py`, `run.sh:57-70`, `constants.py:89-91` | (not listed) | **built**: flock on `c4/build/.pipeline.lock`, 10 s, then exit 2 (M3 answers 3, 5); RENDER and PLAN hold it; M4: APPLY and VERIFY too |
| APPLY refuses without `COMMIT`/`INTENT_CLEAN=yes` | `c4/run.sh:26-28,94`; `pipeline.sh:45-51` passes them | not built yet | PLAN records them in `plan.json`; M4: **built**, `apply.py:47-59`, also refuses a test `INTENT` (§2); M6: DRIFT uses the same guard |
| Line numbers cited from the C4 code | whole document | re-checked at 2115c48 | re-checked at 84fd72e for every line changed at M3; M4: re-checked at 622361b (`plan.py`, `run.sh`, `pipeline.sh` moved); M6: `run.sh` and `pipeline.sh` refs re-checked at 2ce262d |
| §11 note on `CLAUDE.md` | `CLAUDE.md` "Running things" | **resolved**: C4 line added in commit 7d1eb3f | M3 also added the line that only `c4/tests/test_plan_drift.sh` may change `teras-c4` by hand (commit 84fd72e) |
| §12 "not verified" items | `c4/evidence/runner-probes.txt`, `plan-inventory.txt`, `render-matches-c3.txt` | 5 of 7 verified by the M0 probes | 6 of 7: `nft -f` atomicity, `flush table` keeping chains and `diff-flows` on C3's syntax verified at M3; only "VXLAN `local`/`remote` in place on an UP device" is left (not needed) |

---

## 14. IPv6, tenant-only (M10a, DaoPhang's decisions 2026-12-12)

The rules are in `CLAUDE.md` "IPv6 dual-stack"; the schema side is C1's M9a (`c1/README.md`). What C4 does with it:

- **RENDER** writes, per host with an `ipv6-address`, `<address>/<ipv6-prefix-length>` (default 64) on its interface,
  and `::1/128` on every `lo`, into `desired-state.json` `addresses`. At M10a building-iot had no IPv6, because C3's OVS
  flows dropped all IPv6; since C3 allows IoT ICMPv6 and TCP 554 (4bd04e9), the intent gives it `fd00:4962:30::11`/`::12`
  (ADR-011 stage 2). **One text form** (`c4/ipv6.py`): Python `ipaddress`, compressed, lower case, used by RENDER and by PLAN's live
  read, because PLAN compares addresses as text and the intent may spell an address in upper case or unshortened
  (`c1/tests/good-ipv6-text-forms.yaml`). IPv4 text is not touched.
- **PLAN** reads `ip -n <ns> -6 -j addr show` besides `-4` (§5.2), skips link-local `fe80::` (the kernel makes one on
  every interface; nobody owns them), keeps `::1/128`, and compares with the IPv4 rules (§5.1 step 4). No IPv6 route is
  read or written at M10a: every tenant is one L2 segment, and the kernel adds the on-link `/64` route itself
  (M10a step 0). A hand-added IPv6 route is therefore **not** detected until M10b.
- **APPLY** writes `ip -n <ns> addr replace <v6>/<len> dev <if>` (step 5) and `ip -n <ns> addr del ...` (step 6), the
  same commands as for IPv4. **No `nodad`** (DaoPhang): the address goes through duplicate address detection, as an
  address C2 would write. M10a step 0, in a throwaway container built by C2's scripts: after a plain `addr replace`
  the address was `"tentative": true` for 1991 ms (`accept_dad=1`, `dad_transmits=1`, `retrans_time_ms=1000`), and
  replacing an address that already exists does not restart DAD.
- **VERIFY** waits until no IPv6 address is `tentative` (check 7, at most `constants.DAD_WAIT_SECONDS` = 10 s, with the
  addresses still tentative named in the failure), then pings IPv6 inside each tenant (check 8) and proves isolation
  by MAC (check 9). On the live network CHECK and RENDER take longer than DAD, so the wait usually finds nothing; the
  waiting, timeout and `dadfailed` paths are tested on data in `test_plan_rules.py`, and the waiting path also live in
  `test_plan_drift.sh` case 17 (an extra IPv6 address, then the same `check_dad` straight away: it waits > 0 s, then passes).
- **Bootstrap:** at M10a C2's scripts built IPv4 only (they write every host IPv6 address since d042101), so after `bash c4/bootstrap.sh` one `bash c4/pipeline.sh apply` adds the
  4 host IPv6 addresses (the README's rebuild steps already run it; `make_evidence.sh` runner-smoke and the bootstrap
  fallback of `test_plan_drift.sh` run it too).
- `disable_ipv6` is 0 in all 10 namespaces (checked 2026-12-12), so C4 does not own that sysctl.

## 15. Network API (curveball: a leaked API token, DaoPhang's decisions 2026-12-18, ADR-012)

- **What it is:** `c4/api.py`, Python standard library, inside `teras-c4` on 127.0.0.1:8470 (`--network none` and
  ADR-004 unchanged). Endpoints: `POST /api/v1/auth/token`, `GET /api/v1/plan`, `/verify`, `/drift`, `POST
  /api/v1/apply`, `GET /api/v1/health`. Each stage endpoint runs `sh c4/run.sh <stage>` exactly as `pipeline.sh` would
  inside the container, under the same lock; the stage gets the API's environment without the client secrets.
- **Settings are intent** (`api` container, C1 revision 2026-12-12): RENDER -> `build/api-settings.json`; PLAN's
  `compare_api()` (pure; called by `make_plan` after `compare()`, so the fixture-based PLAN tests are unchanged) gives
  `+ create` / `~ update api-settings` with one command, `install -D -m 0644 build/api-settings.json
  build/api/settings.json`, in write step 10 (constants `APPLY_STEPS["api-settings"]`), area `C4`; APPLY runs it like
  any other command; DRIFT reports a hand edit; VERIFY check 10 compares the hash the running API reports with the
  installed file, and checks a wrong secret gets 401; VERIFY's PLAN (check 11) fails on any difference.
- **Committed intent:** `bash c4/pipeline.sh approve` (host, git) copies `c1/intent` and `c1/yang` at HEAD into
  `build/approved/<commit>/` and writes `build/approved/approved.json` (commit and SHA-256 of each file). The API passes
  `COMMIT=<that commit>` and `INTENT_CLEAN=yes` only while the files on disk are exactly those (`api_auth.check_approval`);
  APPLY and DRIFT are refused (409) otherwise, PLAN and VERIFY run with `INTENT_CLEAN=no` (they only print it).
- **Tokens, roles, audit:** `c4/api_auth.py` (rules in its docstring). Expiry = the earlier of the lifetime when issued
  and the lifetime now; revoked IDs and removed clients are refused; the role is read from the intent at each request.
  `build/api/tokens.json` keeps hashes only; `build/api/audit.log` one JSON line per request, never a token or secret.
- **Start:** `bash c4/api.sh start` (secrets from `c4/.env`, passed to `docker exec -e NAME` by name only);
  `bootstrap.sh` step 4 starts it. Without settings (before the first apply) or without secrets, no login works.
- **Not covered:** callers with a shell in `teras-c4` or on the host (they can run the CLI); C5 does not call the API.

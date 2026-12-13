# ADR-008: C4 — Who Writes the Network: C4 for the C2 Area, C3's Script for the C3 Area (Option C)

- Status: Accepted
- Date: 2026-12-06
- Component: C4 — A safe change pipeline (extra ADR; ADR-004 covers where the pipeline runs)
- Author: DaoPhang
- Design: `c4/DESIGN.md` §1 "Who writes what", §6 (APPLY); field by field: `c4/docs/render-mapping.md`

## Context

APPLY has to change the live network so that it matches the intent, and only where it differs (brief: "running twice
changes nothing"). Two groups of objects are involved:

- **C2 area**: routes to the VTEP /32s, addresses, `ip_forward`, tenant bridges, VXLAN interfaces, VTEP ports and host
  interfaces. C2 builds them with `c2/setup_underlay.sh` and `c2/setup_overlays.sh`. C2 calls these "development
  bootstrap scripts" that "do not implement the C4 API pipeline" (`c2/INTEGRATION.md:41-42`), and asks that C4 be "the
  only automated writer responsible for approved route configuration changes" (`c2/INTEGRATION.md:80-81`).
- **C3 area**: the nft table `inet c3_underlay`, the OVS daemons, the `ovs-iot` bridge settings, ports and flows, and
  TX checksum offload on `iot-a0`/`iot-b0`. C3 writes them with `c3/way2-openflow/apply.sh`, which builds the flow
  table and the nft batch from `c3/policy.env` (ADR-003).

We may never edit `c2/` or `c3/` (CLAUDE.md). The question: **who runs the write commands for each area?**

## Options considered

The design (questions Q1/Q2) compared two options for each area. Option C combines them: B for the C2 area, A for the
C3 area.

| Option | How it works | For | Against |
|---|---|---|---|
| A. Re-run the owners' scripts | **C3 area:** call `c3/way2-openflow/apply.sh` with `POLICY_ENV` (pointing to `c4/build/policy.env`) whenever PLAN shows a C3-area change. **C2 area:** the matching option was to wait for C2 scripts that read generated files. | One copy of the policy (C3's). Nothing of C3's logic is copied into C4. | C3's script rewrites the whole nft table every time (`add table` + `flush table` + the table, `c3/way1-nftables/apply.sh:16-28`), so **the counters reset**. It also re-runs the OVS bridge settings, `del-controller`, `nomaster`, `link set ovs-iot up` and `ethtool -K` every time (`c3/way2-openflow/apply.sh:65-76`). It cannot apply the fields C3 hard-codes (`vxlan-dstport` 4789, `ovs-iot`, `vx-iot`, the IoT host names `iot-a`/`iot-b` and their `${host}0` interfaces). For the C2 area there is nothing to call: no C2 script reads generated files (the values are written into `c2/setup_overlays.sh:63-72,84-95` and `c2/setup_underlay.sh:58-69`), and `c2/INTEGRATION.md:80-81` gives route changes to C4. |
| B. C4 writes everything | C4 renders every object, including the flow table and the nft rules, and writes **only the objects that differ**, in both areas (`ip ...`, `nft`, `ovs-vsctl`, `ovs-ofctl`). | Counters are kept for rules that do not change. Every intent field can be applied, including those C3 hard-codes. | C4 holds a second copy of C3's flows and nft rules (priorities, `ct(...)`, `NORMAL`, `drop`, the nft match expressions), and that copy is what reaches the network. It can drift from C3's `apply.sh` when C3 changes it. |
| **C. B for the C2 area, A for the C3 area (chosen)** | C4 writes the **C2 area** itself, one command per differing object. The **C3 area** is written by **one call** of C3's `c3/way2-openflow/apply.sh`, made only when PLAN shows at least one C3-area change. RENDER also writes comparison-only copies of the flow table and the nft table, so PLAN can see C3-area differences; APPLY never writes from them. | Only one **written** copy of the policy (C3's). C2-area changes are exact and owned by name (deletes only what the intent names). Matches `c2/INTEGRATION.md` §4. When nothing differs, nothing runs, so counters and flow durations keep growing (idempotence is visible). | The costs of A in the C3 area: every C3-area change resets the nft counters (C5 must know) and re-runs every OVS setting, and fields C3 hard-codes cannot change (PLAN refuses them). C4 still keeps a comparison-only copy of C3's flow and nft templates, which can drift from C3's script (a test catches that). Until C3 accepts `c4/proposals/c3-policy-env-override.diff`, C3's script reads only `c3/policy.env`, so C4 cannot pass its own rendered policy: PLAN refuses a policy change (below). |

## Decision

**Option C** (DaoPhang, design review 2026-12-06; Q1/Q2, with N1, N3, N4, N5, P1, P3):

- C4 writes the C2 area: `ip ... route replace/del`, `addr replace/del`, `link add/set/del`, `sysctl -w`
  (`c4/DESIGN.md` §6.2). It deletes only objects owned by name: VTEP /32 routes, and the bridges and VXLAN interfaces
  the intent names. Any other object is reported as `! unexpected` and never deleted.
- C3's script writes the C3 area, in one call per APPLY, only when PLAN shows a C3-area change (or `vx-iot` was
  re-created, which takes it out of `ovs-iot`). Order: C2 area first, then the C3 call.
- `C3_POLICY_ENV_SUPPORTED = False` in `c4/constants.py` (to be added at M3) while `POLICY_ENV` appears nowhere in
  `c3/`. Then APPLY runs `STATEFUL=$STATEFUL sh c3/way2-openflow/apply.sh` only if the rendered `policy.env` values
  equal `c3/policy.env`'s; otherwise PLAN refuses: `policy change needs c3-policy-env-override.diff (C3)`. When C3
  merges the diff, the setting is flipped to `True` in its own commit and APPLY passes
  `POLICY_ENV=/workspace/c4/build/policy.env`.
  Update 2026-12-12: C3 merged the diff (2c179df) and 14024da set `C3_POLICY_ENV_SUPPORTED = True`; both came into
  `c1-c4` with the merge of `team-c2-c3-integration` (3b5e9e0). The decision itself is unchanged.
- C3-area extras: extra flows and extra rules in chain `input` are removed by C3's script (`replace-flows`, `flush
  table`). Extra chains in `c3_underlay` and extra `ovs-iot` ports are `! unexpected`; VERIFY fails until someone
  removes them by hand.
- `c4/tests/test_render_matches_c3.sh` (M3) proves that after C3's script runs, the live flows and nft rules equal
  C4's comparison-only files, and fails if `C3_POLICY_ENV_SUPPORTED` and C3's `apply.sh` disagree about `POLICY_ENV`.

## Evidence

- C3's script writes the whole C3 area on every run: it runs Way 1 (`c3/way2-openflow/apply.sh:14`), whose nft batch is
  `add table` + `flush table` + the table in one `nft -f` (`c3/way1-nftables/apply.sh:16-28`), then sets
  `datapath_type=netdev fail-mode=secure` in the same transaction as `add-br` (`way2-openflow/apply.sh:65`), adds the
  ports, and runs `replace-flows` (`:77`). `c3/evidence/way1-idempotent.txt`: "IDEMPOTENT: same rules after 2 runs"
  (same rules; the counters are reset).
- `ovs-ofctl diff-flows` compares the switch with a file without changing it, so a comparison-only copy works:
  `c4/evidence/runner-probes.txt` probe 2 (OVS 2.17.9; needs `--no-stats` files; `-` = switch only, `+` = file only,
  exit 2 when different). `nft -s list table` gives the rules without counters (probe 1).
- C3's script run from the pipeline image gives `test_policy.sh` PASS 7 / FAIL 0 (`c4/evidence/runner-smoke.txt`).
- `POLICY_ENV` appears nowhere in `c3/` (`grep -rn POLICY_ENV c3` is empty, 2026-12-06). The diff that adds it was
  tested on a scratch copy (`c4/proposals/README.md`): 7/7, and a changed copy allowing TCP 23 adds the telnet flow.
- RENDER's `policy.env` already has the same 7 keys and values as `c3/policy.env` (`c4/tests/test_render.sh`, 13/0,
  `c4/evidence/pipeline-render.txt`), so APPLY can call C3's script as it is today.

## Consequences

- Cost: two write paths in APPLY (C4's own commands, and one call of C3's script). Every C3-area change resets the nft
  counters of `c3_underlay` and re-applies all of Way 2; C5 must not read a counter reset as an attack stopping. C4
  keeps comparison-only flow and nft templates in `c4/constants.py`, which must follow C3's `apply.sh` (the test above
  fails when they do not). Until C3 merges the `POLICY_ENV` diff, the pipeline cannot change the access policy
  (allowed VNIs, IoT TCP ports, VTEP peers): PLAN refuses with a message that names the diff.
- PLAN refuses changes C3's script cannot make (`vxlan-dstport`, the OVS bridge name, `vx-iot`, the IoT host
  interface names: all hard-coded in `c3/`), with "not supported by C3's apply.sh; needs a C3 change".
- We would change this decision if: C3 adds a print-only mode to `apply.sh` (C4 then drops its comparison copy and
  compares with C3's own output); C3 merges the `POLICY_ENV` diff (C4 flips the setting; the split stays); the nft
  counter reset on every C3-area change turns out to break C5's monitoring (then C4 would write the nft table itself,
  moving toward option B for the nft table only); or C3's `apply.sh` changes so often that the comparison test keeps failing.

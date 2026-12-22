# RENDER mapping: intent field -> what RENDER produces

Status: **v4, final** (2026-12-06), updated for M3 (PLAN, commit 84fd72e), no open questions: Option C (decided Q1/Q2, [ADR-008](../../docs/adr/ADR-008-c4-who-writes-the-c3-area.md)),
comparison-only flow and nft files (N1), ownership by name (N5). Written from `teras-hub-network/`, read-only; nothing
was run for the draft. Copied from `../c4-design-draft/render-mapping.md` (verbatim in commit c1e5600); the former
"T1 to confirm" items are resolved against the C4 code at commit 2115c48 (see [../DESIGN.md](../DESIGN.md) §13).

- "Intent" line numbers are in `c1/intent/teras-hub.yaml`.
- "Must match" gives the C2/C3 file and line that creates the same thing today.
- **Area / writer**: **C2 -> C4** = C4 writes the differing object itself; **C3 -> script** = C3's
  `way2-openflow/apply.sh` writes it, called by APPLY with `POLICY_ENV=c4/build/policy.env` when PLAN shows any C3-area
  change; **refuse** = PLAN refuses a change to this field (§6).
- Until C3 applied `c3-policy-env-override.diff` (merged 2026-12-12, 2c179df), the C3 script was called only if the
  rendered `policy.env` values equal `c3/policy.env`'s; otherwise PLAN refused: `policy change needs
  c3-policy-env-override.diff (C3)` (N3). Now `C3_POLICY_ENV_SUPPORTED` is `True` and that refusal is not given.
- RENDER writes to `c4/build/`: `policy.env`, `apply.env`, `routes`, `desired-state.json` (the other C2-area objects
  and the C3 area's expected OVS settings), and the **comparison-only** files `ovs-iot.flows` and
  `nft/<vtep>.c3_underlay.json` (N1; PLAN compares with them, APPLY never writes from them). M3: all built,
  `render.py:109-338`.
- M3: PLAN reads whole tables per namespace and filters in Python (`ip -n <ns> -d -j link show`, `ip -n <ns> -4 -j addr
  show`, `ip -n <ns> -j route show`, `nft -j -s list table inet c3_underlay`; [../DESIGN.md](../DESIGN.md) §5.2). The
  "Live object PLAN reads" column below still names the object (`... route show 10.62.255.1/32` = that route in the
  full table).
- **Deleted when extra** (N5): only objects owned by name: VTEP /32 routes, addresses on the interfaces the intent names
  (M3 answer 2; not `lo`), and the VXLAN interfaces and bridges named
  in the intent. Extra flows and extra rules in `c3_underlay`'s `input` chain are removed by C3's script (N4). Extra
  `ovs-iot` ports and every other device are `unexpected`, never deleted.
- Qn / Nn / Pn = decided questions (see [../DESIGN.md](../DESIGN.md)). "T1" = the C4 code built so far (M0-M3).
  **Not built yet** = the C4 code does not have it yet.

---

## 1. Underlay

| Intent field (line) | Value | RENDER produces | Area / writer | Live object PLAN reads | Must match (file:line) | Notes |
|---|---|---|---|---|---|---|
| `underlay.vxlan-dstport` (YANG default `yang:98`; comment `intent:6-7`) | `4789` | desired-state: `dstport 4789` on every VXLAN interface | **refuse** on change (C3 hard-codes 4789 in nft) | `ip -n <vtep> -d -j link show` | `c2/setup_overlays.sh:66,72`; `c3/way1-nftables/apply.sh:23,26` | "not supported by C3's apply.sh; needs a C3 change" (Q1). Also hard-coded in `c3/tests/test_policy.sh:43,52`. |
| `vtep[].name` (11, 14) | `vtep-a`, `vtep-b` | desired-state: namespaces; "A"/"B" = sorted by name (Q8); `OVS_RUNDIR=/var/run/c3-ovs/<name>` | **refuse** on change: `needs rebuild` (Q3) | `ip netns list` | `c2/setup_underlay.sh:13`; `c3/way2-openflow/apply.sh:49,80-81` | RENDER refuses anything but exactly two VTEPs (Q8; built: `render.py:70-73`). |
| `vtep[vtep-a].address` (12) | `10.62.255.1` | `policy.env` `VTEP_A_IP=10.62.255.1`; desired-state: `10.62.255.1/32` on `lo` (vtep-a), VXLAN `local` (vtep-a) and `remote` (vtep-b), route destinations on vtep-b, r1, r2 | C2 -> C4 (address, VXLAN, routes); C3 -> script (nft peer on vtep-b) | `ip -n vtep-a -j addr show`; `ip -n vtep-b -d -j link show`; `ip -n vtep-b -j route show 10.62.255.1/32`; `ip -n <r> -j route show 10.62.255.1/32` | `c3/policy.env:6`; `c2/setup_underlay.sh:54,58,60,68-69`; `c2/setup_overlays.sh:65,72` | `/32` is a constant (§4). |
| `vtep[vtep-b].address` (15) | `10.62.255.2` | `policy.env` `VTEP_B_IP=10.62.255.2`; mirrored | as above | mirrored | `c3/policy.env:7`; `c2/setup_underlay.sh:55,59,61,65-66`; `c2/setup_overlays.sh:66,71` | |
| `vtep[vtep-a].accept-vxlan-from` (13) | `["10.62.255.2"]` | no own output: C3 builds `udp dport 4789 ip saddr != 10.62.255.2 counter drop comment "c3: VXLAN from unknown VTEP"` from `VTEP_B_IP` | C3 -> script | `ip netns exec vtep-a nft -j -s list table inet c3_underlay` | `c3/way1-nftables/apply.sh:23,59` | RENDER refuses more than one address, and refuses if it is not the other VTEP's address (Q9). |
| `vtep[vtep-b].accept-vxlan-from` (16) | `["10.62.255.1"]` | same, from `VTEP_A_IP` | C3 -> script | `ip netns exec vtep-b nft -j -s list table inet c3_underlay` | `c3/way1-nftables/apply.sh:23,60` | as above |
| `router[].name` (18, 19) | `r1`, `r2` | desired-state: namespaces; `net.ipv4.ip_forward=1` | rename: `needs rebuild`; forwarding: C2 -> C4 | `ip netns list`; `ip netns exec <r> sysctl -n net.ipv4.ip_forward` | `c2/setup_underlay.sh:13,50-51` | `ip_forward=1` is a constant (§4). |
| `link[].name` (21, 25, 29, 33) | `vtep-a-r1` ... | key of the veth pair in plan lines | - | - | none (C1-chosen, `c1/README.md:100`) | Label only. |
| `link[].end[].node` | e.g. `vtep-a` / `r1` | desired-state: namespace of each veth end | change: `needs rebuild` (Q3) | `ip -n <node> -d -j link show` | `c2/setup_underlay.sh:31-32,44-47` | |
| `link[].end[].interface` | `a-r1`/`r1-a`, `r1-b`/`b-r1`, `a-r2`/`r2-a`, `r2-b`/`b-r2` | desired-state: veth pair, both ends `up` | change: `needs rebuild` (Q3); `up`: C2 -> C4 | `ip -n <node> -d -j link show <if>` | `c2/setup_underlay.sh:30,38-39,44-47` | Also hard-coded in `c2/tests/check_underlay_health.sh:34-38`. |
| `link[].end[].address` + `prefix-length` | `10.62.0.1/30` ... `10.62.0.14/30` | desired-state: address on that interface | C2 -> C4 | `ip -n <node> -j addr show dev <if>` | `c2/setup_underlay.sh:35-36,44-47` | Also route next hops (below). Hard-coded in `check_underlay_health.sh:34-38`. |
| `path[r1]` (38-40) | `r1`, primary, `100` | desired-state: `vtep-a 10.62.255.2/32 via 10.62.0.2 metric 100`; `vtep-b 10.62.255.1/32 via 10.62.0.5 metric 100` | C2 -> C4 | `ip -n vtep-a -j route show 10.62.255.2/32`; `ip -n vtep-b -j route show 10.62.255.1/32` | `c2/setup_underlay.sh:65,68` | Next hop = the router's end on the link to that VTEP (`intent:24,27`). Destination = the other VTEP. `role` has no network object. |
| `path[r2]` (41-43) | `r2`, backup, `200` | desired-state: `vtep-a 10.62.255.2/32 via 10.62.0.10 metric 200`; `vtep-b 10.62.255.1/32 via 10.62.0.13 metric 200` | C2 -> C4 | as above | `c2/setup_underlay.sh:66,69` | Metric change = one `~ update`, applied add-new-then-delete-old (Q6). Extra routes to a VTEP /32 are deleted: owned by name (N5). |
| (derived from `link` + `vtep.address`) | - | desired-state router routes: `r1 10.62.255.1/32 via 10.62.0.1`, `r1 10.62.255.2/32 via 10.62.0.6`, `r2 10.62.255.1/32 via 10.62.0.9`, `r2 10.62.255.2/32 via 10.62.0.14` (no metric) | C2 -> C4 | `ip -n <r> -j route show 10.62.255.1/32`, `... 10.62.255.2/32` | `c2/setup_underlay.sh:58-61` | Next hop = the VTEP's end on the link to that router (`intent:23,28,31,36`). |

## 2. Tenants

Rows use startup; research and building-iot follow the same rule (values in brackets).

| Intent field (line) | Value | RENDER produces | Area / writer | Live object PLAN reads | Must match (file:line) | Notes |
|---|---|---|---|---|---|---|
| `tenant[].name` (47, 54, 61) | `startup` (`research`, `building-iot`) | plan labels; selects the restricted tenant and the OVS bridge's ports | - | - | `c2/setup_overlays.sh:84,89,94` (printed only) | |
| `tenant[].vni` (48, 55, 62) | `1001` (`1002`, `1003`) | desired-state: VXLAN `id` on the tenant's VXLAN interface, both VTEPs | C2 -> C4 (delete + re-create) | `ip -n <vtep> -d -j link show <vx>` | `c2/setup_overlays.sh:65,71` with args `:84,89,94` | Re-creating `vx-iot` takes it out of `ovs-iot`, so it also schedules C3's script (N12). Hard-coded in `c2/tests/test_topology.sh:120-126`. |
| `tenant[].bridge` (49, 56, 63) | `br-st` (`br-rs`, `br-iot`) | desired-state: Linux bridge, both VTEPs, `up`, master of the tenant's ports and VXLAN interface; building-iot: `policy.env` `IOT_BRIDGE=br-iot` | C2 -> C4; rename: `needs rebuild` (interface name) | `ip -n <vtep> -d -j link show` | `c2/setup_overlays.sh:47-52,57-58,75-76`; `c3/policy.env:13` | Under Way 2 `br-iot` stays empty; PLAN ignores that (Q11). `IOT_BRIDGE` is read only by `c3/way2-openflow/remove.sh:9`. Bridges named in the intent are owned (can be deleted); any other bridge is `unexpected`, never deleted (N5). |
| `tenant[].vxlan-interface` (50, 57, 64) | `vx-st` (`vx-rs`, `vx-iot`) | desired-state: VXLAN interface, `local` own VTEP, `remote` other VTEP, `dstport`, MTU, master (building-iot: port of `ovs-iot`), `up` | C2 -> C4 (`vx-iot` membership in `ovs-iot`: C3 -> script); rename: `needs rebuild`; `vx-iot` rename also **refuse** (C3) | `ip -n <vtep> -d -j link show <vx>`; `ovs-vsctl --timeout=2 list-ports ovs-iot` | `c2/setup_overlays.sh:63-79`; `c3/way2-openflow/apply.sh:67` | `vx-iot` hard-coded in `way1:52`, `way2:67`, `remove.sh:9`, `test_policy.sh:64`. VXLAN interfaces named in the intent are owned (can be deleted, e.g. for re-creation); any other VXLAN device (`badvni` in vtep-a, `rogue` in r2) is `unexpected`, never deleted (N5). |
| `tenant[].mtu` (YANG default `yang:272`) | `1450` | desired-state: MTU on host interfaces, VTEP ports, VXLAN interface | C2 -> C4 | `ip -n <ns> -d -j link show <if>` | `c2/setup_overlays.sh:54-58,75-76` | Hard-coded in `c3/tests/test_policy.sh:45`. |
| `host[].name` (52-53, 59-60, 66-67) | `startup-a`, `startup-b` (`research-a/b`, `iot-a/b`) | desired-state: namespace | change: `needs rebuild`; IoT hosts also **refuse** (C3) | `ip netns list` | `c2/setup_overlays.sh:25-30` | `iot-a`/`iot-b` hard-coded in `c3/way2-openflow/apply.sh:75`, `remove.sh:13`, `test_policy.sh:31-37`. |
| `host[].address` + `prefix-length` | `10.62.10.11/24`, `.12/24` (research: same, on purpose; iot: `10.62.30.11/24`, `.12/24`) | desired-state: address on the host interface | C2 -> C4 | `ip -n <host> -j addr show dev <if>` | `c2/setup_overlays.sh:44-45` with args `:85,90,95` | Tests hard-code `10.62.10.12`, `10.62.30.12`. |
| `host[].ipv6-address` + `ipv6-prefix-length` (M10a) | `fd00:4962:10::11/64`, `::12/64` (research: same, on purpose); iot `fd00:4962:30::11/64`, `::12/64` (ADR-011 stage 2) | desired-state: address on the host interface, in `c4/ipv6.py`'s text form (compressed, lower case); `::1/128` on every `lo` | C2 bootstrap (`setup_overlays.sh`; iot since d042101), then C4 | `ip -n <host> -6 -j addr show` (scope `link` skipped) | none | VERIFY: `c4/tests/test_ipv6_tenants.sh`, `test_isolation.sh` read the hosts from the intent. |
| `host[].vtep` | `vtep-a` / `vtep-b` | desired-state: the VTEP namespace of the host's `vtep-port`; building-iot: which port is `IOT_PORT_A` / `IOT_PORT_B` | change: `needs rebuild` (moves a veth) | `ip -n <vtep> -d -j link show <port>` | `c2/setup_overlays.sh:35,41` | |
| `host[].interface` | `st-a0`, `st-b0` (`rs-a0/b0`, `iot-a0/b0`) | desired-state: veth end in the host, MTU, `up`; IoT hosts: TX offload off | MTU/up: C2 -> C4; TX offload: C3 -> script (tracked, Q11); rename: `needs rebuild`, IoT also **refuse** (C3) | `ip -n <host> -d -j link show <if>`; `ip netns exec iot-a ethtool -k iot-a0` | `c2/setup_overlays.sh:32-34,38-40,54-55`; `c3/way2-openflow/apply.sh:76` | C3 derives the IoT interface as `${host}0` (`way2:76`). |
| `host[].vtep-port` | `va-st0`, `vb-st0` (`va-rs0/vb-rs0`, `va-iot0/vb-iot0`) | desired-state: veth peer in the VTEP, MTU, master, `up`; building-iot: `policy.env` `IOT_PORT_A=va-iot0`, `IOT_PORT_B=vb-iot0`, port of `ovs-iot` | MTU/up/master: C2 -> C4 (IoT ports: no master); `ovs-iot` membership: C3 -> script; rename: `needs rebuild` | `ip -n <vtep> -d -j link show <port>`; `ovs-vsctl --timeout=2 list-ports ovs-iot` | `c2/setup_overlays.sh:33,39,57-61`; `c3/policy.env:14-15`; `c3/way2-openflow/apply.sh:67-70` | |

## 3. Access policy and OVS (all C3 area)

| Intent field (line) | Value | RENDER produces | Area / writer | Live object PLAN reads | Must match (file:line) | Notes |
|---|---|---|---|---|---|---|
| `access-policy.implementation` (70) | `openflow` | `apply.env` `IMPLEMENTATION=openflow` (built: `render.py:133-138`, default `openflow`); selects Way 2: OVS objects in desired-state; **no** `netdev c3_iot` table | `nftables` is refused by CHECK step 3/3 and PLAN (Q7; built at M3) | `nft list tables`; `ovs-vsctl --timeout=2 list-br` | `c3/way2-openflow/apply.sh` (whole file; `c3_iot` removed at `:15`) | |
| `access-policy.stateful` (71) | `true` | `apply.env` `STATEFUL=1` | C3 -> script (environment) | `diff-flows` vs `c4/build/ovs-iot.flows` (N1) | `c3/way2-openflow/apply.sh:21-33` | Not a `policy.env` key. YANG forces `true` with openflow (`yang:328-332`). |
| `access-policy.allowed-vni` (72) | `[1001, 1002, 1003]` | `policy.env` `ALLOWED_VNIS="1001 1002 1003"` | C3 -> script | `nft -j -s list table inet c3_underlay` | `c3/policy.env:10`; `c3/way1-nftables/apply.sh:10,26` | Live nft shows `{ 0x3e9, 0x3ea, 0x3eb }` (`c3/evidence/way1-rules-vtep-a.txt:5`). |
| `restricted-tenant[].tenant` (74) | `building-iot` | selects the tenant behind `IOT_BRIDGE`, `IOT_PORT_A`, `IOT_PORT_B` and the `ovs-iot` ports | - | - | `c3/policy.env:13-15` | RENDER refuses more than one restricted tenant (Q8). |
| `allow[arp]` (76) | `arp` | nothing: C3 always emits `table=0,priority=10,arp,actions=NORMAL` | C3 -> script | `diff-flows` vs `c4/build/ovs-iot.flows` (N1) | `c3/way2-openflow/apply.sh:24` | YANG requires the entry (`yang:375-379`). |
| `allow[icmp]` (77) | `icmp` | nothing: C3 always emits `table=1,priority=90,ct_state=+trk+new,icmp,actions=ct(commit),NORMAL` | C3 -> script | `diff-flows` vs `c4/build/ovs-iot.flows` (N1) | `c3/way2-openflow/apply.sh:28` | YANG requires it (`yang:380-384`). |
| `allow[cctv-rtsp]` (78) | `tcp`, `554` | `policy.env` `IOT_ALLOWED_TCP_PORTS="554"` | C3 -> script | `diff-flows` vs `c4/build/ovs-iot.flows` (N1) | `c3/policy.env:19`; `c3/way2-openflow/apply.sh:29-31` | Several ports joined with spaces. Read by `test_policy.sh:32-33`. |
| `allow[].name` | `arp`, `icmp`, `cctv-rtsp` | nothing (flows have no names; no cookie for now, Q12) | - | - | - | Cookie per rule: idea for C3. |
| `ovs.bridge[].name` (82) | `ovs-iot` | desired-state: bridge in each VTEP's OVS, `datapath_type=netdev`, interface up | C3 -> script; change: **refuse** (C3 hard-codes `ovs-iot`) | `ovs-vsctl --timeout=2 list-br`; `get bridge ovs-iot datapath_type`; `ip -n <vtep> -j link show ovs-iot` | `c3/way2-openflow/apply.sh:65,71` | Hard-coded in `apply.sh:65-77`, `remove.sh:8`. |
| `ovs.bridge[].tenant` (83) | `building-iot` | desired-state ports: `va-iot0`+`vx-iot` (vtep-a), `vb-iot0`+`vx-iot` (vtep-b) | C3 -> script | `ovs-vsctl --timeout=2 list-ports ovs-iot` | `c3/way2-openflow/apply.sh:67-70,80-81` | Extra ports: `unexpected`, never deleted (N4). |
| `ovs.bridge[].fail-mode` (84) | `secure` | desired-state: `fail-mode secure`, both VTEPs | C3 -> script | `ovs-vsctl --timeout=2 get-fail-mode ovs-iot` | `c3/way2-openflow/apply.sh:65` | YANG allows only `secure`. VERIFY checks it too. |

---

## 4. Constants: values C2/C3 set that no intent field controls

Kept in **one constants file in `c4/`** (decided Q10: `c4/constants.py`, N14). No schema change now. Under Option C, the C3 rows are
written by C3's script; C4 needs them only so PLAN knows the expected value.

| Value | Where in C2/C3 | Area |
|---|---|---|
| VTEP loopback prefix `/32` | `c2/setup_underlay.sh:54-55` | C2 |
| `lo up` in every namespace | `c2/setup_underlay.sh:17`, `c2/setup_overlays.sh:29` | C2 |
| `net.ipv4.ip_forward=1` on routers | `c2/setup_underlay.sh:50-51` | C2 |
| links and ports `up` | `c2/setup_underlay.sh:38-39`; `c2/setup_overlays.sh:51,54-55,60-61,78-79` | C2 |
| router routes without a metric | `c2/setup_underlay.sh:58-61` | C2 |
| nft table `inet c3_underlay`, chain `input`, hook `input priority 0`, `policy accept`, comments, `counter drop`, VNI offset `@th,96,24` | `c3/way1-nftables/apply.sh:17-28` | C3 |
| OVS run dir `/var/run/c3-ovs/<vtep>` | `c3/way2-openflow/apply.sh:49` | C3 |
| `datapath_type=netdev` | `c3/way2-openflow/apply.sh:65` | C3 |
| no controller | `c3/way2-openflow/apply.sh:66`; ADR-003 | C3 |
| OpenFlow 1.3 | `c3/way2-openflow/apply.sh:77` | C3 |
| flow tables, priorities, `ct(...)`, `NORMAL`, `drop` | `c3/way2-openflow/apply.sh:23-32` | C3 (C4 also renders a comparison-only copy, N1) |
| TX checksum offload off on `iot-a0`, `iot-b0` | `c3/way2-openflow/apply.sh:72-76` | C3 (tracked, Q11) |

---

## 5. Rendered files (from the current intent)

### 5.1 `c4/build/policy.env`

Same 7 keys and value formats as `c3/policy.env:6-19`.

```sh
VTEP_A_IP=10.62.255.1
VTEP_B_IP=10.62.255.2
ALLOWED_VNIS="1001 1002 1003"
IOT_BRIDGE=br-iot
IOT_PORT_A=va-iot0
IOT_PORT_B=vb-iot0
IOT_ALLOWED_TCP_PORTS="554"
```

| Key | From intent | Rule |
|---|---|---|
| `VTEP_A_IP` | first VTEP sorted by name: `vtep-a` (12) | Q8 |
| `VTEP_B_IP` | second VTEP sorted by name: `vtep-b` (15) | Q8 |
| `ALLOWED_VNIS` | `access-policy.allowed-vni` (72) | space-separated, intent order, quoted |
| `IOT_BRIDGE` | `tenant[building-iot].bridge` (63) | the restricted tenant's Linux bridge, not `ovs.bridge.name` |
| `IOT_PORT_A` | `vtep-port` of the building-iot host on VTEP "A" (66) | |
| `IOT_PORT_B` | `vtep-port` of the building-iot host on VTEP "B" (67) | |
| `IOT_ALLOWED_TCP_PORTS` | `allow[protocol=tcp].port` of the restricted tenant (78) | space-separated, quoted |

### 5.2 `c4/build/apply.env`

```sh
# Generated by c4/render.py from c1/intent/teras-hub.yaml. Do not edit: change the intent.
IMPLEMENTATION=openflow
STATEFUL=1
```

(The real output, `c4/evidence/pipeline-render.txt`.) `IMPLEMENTATION` from `access-policy.implementation: openflow`
(70; YANG default `openflow`), `STATEFUL` from `access-policy.stateful: true` (71; default `true`), `render.py:133-138`.
Read by APPLY: `STATEFUL` is passed to `c3/way2-openflow/apply.sh` (`:21`); `IMPLEMENTATION` lets APPLY refuse anything
but `openflow` without reading the intent. No `INTENT`/`COMMIT` record: APPLY re-runs CHECK, RENDER and PLAN itself
from the committed intent (N9).

### 5.3 Comparison-only files: `c4/build/ovs-iot.flows` and `c4/build/nft/<vtep>.c3_underlay.json` (decided N1; built at M3)

RENDER writes these from the intent so PLAN can compare the live C3 area with them. **APPLY never writes from them**:
C3's script still writes the flows and nft rules. They must equal what C3's script produces with the same values;
`c4/tests/test_render_matches_c3.sh` checks that the live flows and nft rules C3's script wrote in `teras-c4` equal these
files (M3: 5/0, evidence `c4/evidence/render-matches-c3.txt`, N13). If C3 adds a print-only mode, switch to it and drop
this copy. The templates live in `c4/constants.py` with the other constants (N14): `C3_FLOWS_STATEFUL`,
`C3_FLOWS_STATELESS` (copied from `c3/way2-openflow/apply.sh:21-43`), `NFT_UNDERLAY_CHAIN_SPEC`, `NFT_PEER_COMMENT`,
`NFT_VNI_COMMENT`, `NFT_VNI_PAYLOAD` (`constants.py:38-80`); RENDER fills them in `render.py:267-305`.

PLAN compares flows with `ovs-ofctl -O OpenFlow13 diff-flows ovs-iot c4/build/ovs-iot.flows`, and nft with
`nft -j -s list table inet c3_underlay` without the `metainfo` object and without `handle` fields, against
`nft/<vtep>.c3_underlay.json` (M3: JSON, DaoPhang's M3 answer 2; the v4 text had a text `.nft` file). Probes
(`c4/evidence/runner-probes.txt`, probes 1-2; M3 in `render-matches-c3.txt`):

- `diff-flows` needs a file in `--no-stats` form: a raw `dump-flows` file fails at its header line
  (`ovs-ofctl: ...:1: must specify an action`, exit 1). `-` = only in the first argument (the switch), `+` = only in
  the second (the file); exit 0 equal, exit 2 different. M3: `ovs-iot.flows` in C3's `table=...,actions=...` syntax is
  accepted (exit 0 against the live flows on both VTEPs).
- `nft -j -s` gives JSON with decimal VNIs, `"prio": 0` and `"counter": null`, so no hex or `priority filter`
  normalisation is needed.

`c4/build/ovs-iot.flows` (`c3/way2-openflow/apply.sh:23-32`, `STATEFUL=1`, port 554), the same on both VTEPs:

```
table=0,priority=100,ip,actions=ct(table=1)
table=0,priority=10,arp,actions=NORMAL
table=0,priority=0,actions=drop
table=1,priority=100,ct_state=+trk+est,actions=NORMAL
table=1,priority=100,ct_state=+trk+rel,actions=NORMAL
table=1,priority=90,ct_state=+trk+new,icmp,actions=ct(commit),NORMAL
table=1,priority=90,ct_state=+trk+new,tcp,tp_dst=554,actions=ct(commit),NORMAL
table=1,priority=0,actions=drop
```

`c4/build/nft/vtep-a.c3_underlay.json` (`c3/way1-nftables/apply.sh:19-28`; `vtep-b` has `10.62.255.1`), the
`"nftables"` list, one object per line here (the file is pretty-printed, keys sorted). The `add table` / `flush table`
lines of C3's batch (`:17-18`) have no object of their own, because the file is only compared, never applied:

```
{"table": {"family": "inet", "name": "c3_underlay"}}
{"chain": {"family": "inet", "hook": "input", "name": "input", "policy": "accept", "prio": 0, "table": "c3_underlay", "type": "filter"}}
{"rule": {"chain": "input", "comment": "c3: VXLAN from unknown VTEP", "expr": [{"match": {"left": {"payload": {"field": "dport", "protocol": "udp"}}, "op": "==", "right": 4789}}, {"match": {"left": {"payload": {"field": "saddr", "protocol": "ip"}}, "op": "!=", "right": "10.62.255.2"}}, {"counter": null}, {"drop": null}], "family": "inet", "table": "c3_underlay"}}
{"rule": {"chain": "input", "comment": "c3: unknown VNI", "expr": [{"match": {"left": {"payload": {"field": "dport", "protocol": "udp"}}, "op": "==", "right": 4789}}, {"match": {"left": {"payload": {"base": "th", "len": 24, "offset": 96}}, "op": "!=", "right": {"set": [1001, 1002, 1003]}}}, {"counter": null}, {"drop": null}], "family": "inet", "table": "c3_underlay"}}
```

The same table as C3's batch writes it, in text: `udp dport 4789 ip saddr != 10.62.255.2 counter drop comment "c3: VXLAN
from unknown VTEP"` and `udp dport 4789 @th,96,24 != { 1001, 1002, 1003 } counter drop comment "c3: unknown VNI"` in
`chain input { type filter hook input priority 0; policy accept; }`. With a single allowed VNI, nft lists the right-hand
side as the plain value (`1001`, text `!= 0x3e9`), not a `set`, so RENDER writes the plain value then (M3 answer 6:
found by `c4/tests/probe_nft_single_vni.sh` in a throwaway namespace, `c4/evidence/plan-inventory.txt` section 5; RENDER
had written `{"set": [1001]}`, which PLAN would have shown as a changed rule). nft also lists the set sorted, as RENDER
writes it.

What C3's script cleans up when it runs (decided N4, checked in the code):

- Extra flows: removed. `c3/way2-openflow/apply.sh:77` runs `ovs-ofctl -O OpenFlow13 replace-flows ovs-iot "$FLOWS"`.
- Extra rules in chain `input`: removed. `c3/way1-nftables/apply.sh:16-19` runs `add table` + `flush table` + the table
  in one `nft -f` batch (M3 step 0: the batch is all-or-nothing, [../DESIGN.md](../DESIGN.md) §12 probe 7).
- **Extra chains in `c3_underlay`: not removed.** M3 step 0 showed `flush table` keeps an extra chain and empties it
  (DESIGN §12 probe 8). PLAN reports an extra chain as `! unexpected`, never deleted; VERIFY fails until it is removed by
  hand (P1). Suggested to C3: `add table` + `delete table` + table in the same batch instead of `flush table`.
- Extra `ovs-iot` ports: not removed (the script only runs `--may-exist add-port`, `:69`), so PLAN reports them as
  `unexpected` (N4).

### 5.4 `c4/build/routes` (C2 area, written by C4)

| Namespace | Route | From intent | Must match |
|---|---|---|---|
| vtep-a | `10.62.255.2/32 via 10.62.0.2 metric 100` | 15, 24, 40 | `c2/setup_underlay.sh:65` |
| vtep-a | `10.62.255.2/32 via 10.62.0.10 metric 200` | 15, 32, 43 | `c2/setup_underlay.sh:66` |
| vtep-b | `10.62.255.1/32 via 10.62.0.5 metric 100` | 12, 27, 40 | `c2/setup_underlay.sh:68` |
| vtep-b | `10.62.255.1/32 via 10.62.0.13 metric 200` | 12, 35, 43 | `c2/setup_underlay.sh:69` |
| r1 | `10.62.255.1/32 via 10.62.0.1` | 12, 23 | `c2/setup_underlay.sh:58` |
| r1 | `10.62.255.2/32 via 10.62.0.6` | 15, 28 | `c2/setup_underlay.sh:59` |
| r2 | `10.62.255.1/32 via 10.62.0.9` | 12, 31 | `c2/setup_underlay.sh:60` |
| r2 | `10.62.255.2/32 via 10.62.0.14` | 15, 36 | `c2/setup_underlay.sh:61` |

---

## 6. Refusals: changes the pipeline will not apply

### 6.1 RENDER refuses the intent (decided Q8, Q9; built in `render.py:67-179`)

Printed as `RENDER REFUSED: <message>. Nothing was written.`, exit 1 (`render.py:405-408`). Exact messages: DESIGN.md §4.

| Condition | Why | Code |
|---|---|---|
| not exactly two VTEPs | `policy.env` has only `VTEP_A_IP`, `VTEP_B_IP` (`c3/policy.env:6-7`); C3 loops over `vtep-a vtep-b` (`way2:80-81`, `remove.sh:5`) | `render.py:70-73` |
| more than one restricted tenant (or none) | one set of `IOT_*` keys (`c3/policy.env:13-19`) | `render.py:90-92` |
| the restricted tenant is not in the tenant list | its bridge and ports fill `IOT_*` | `render.py:97` |
| `accept-vxlan-from` without exactly one address | C3's rule takes one peer (`ip saddr != $peer`, `way1:23`) | `render.py:78-79` |
| `accept-vxlan-from` is not the other VTEP's address | C3 uses the other VTEP's IP as the peer (`way1:59-60`) | `render.py:81-82` |
| the **restricted** tenant without exactly one host on each VTEP | `IOT_PORT_A`/`IOT_PORT_B` need one port per VTEP (other tenants are not checked) | `render.py:103-105` |
| a `policy.env` value with characters other than `A-Z a-z 0-9 . _ -` | the value goes unquoted or in `"..."` into a file C3's scripts `source` | `render.py:56,127-128` |
| not exactly one link between a VTEP and a path router | the route's next hop is the router's address on that link | `render.py:148-150` |
| M3: not exactly one OVS bridge, or it does not carry the restricted tenant | C3's script builds exactly one bridge, `ovs-iot`, for the IoT ports (`way2:65-70`) | `render.py:172-179` |

### 6.2 PLAN refuses: "not supported by C3's apply.sh; needs a C3 change" (decided Q1; built at M3, `plan.py:111-130`)

| Intent field changed | C3 hard-codes it at |
|---|---|
| `underlay.vxlan-dstport` | `c3/way1-nftables/apply.sh:23,26` (4789) |
| `ovs.bridge[].name` | `c3/way2-openflow/apply.sh:65-77`; `remove.sh:8` (`ovs-iot`) |
| building-iot `vxlan-interface` | `c3/way2-openflow/apply.sh:67`; `remove.sh:9`; `c3/way1-nftables/apply.sh:52` (`vx-iot`) |
| building-iot host `name` / `interface` | `c3/way2-openflow/apply.sh:75-76`; `remove.sh:13-14` (`iot-a`/`iot-b`, `${host}0`) |

### 6.3 PLAN refuses: "needs rebuild" (decided Q3)

Any change to a namespace (`vtep[].name`, `router[].name`, `host[].name`), a veth link (`link[].end[].node`,
`host[].vtep`) or an interface name (`link[].end[].interface`, `tenant[].bridge`, `tenant[].vxlan-interface`,
`host[].interface`, `host[].vtep-port`). Some fields hit both 6.2 and 6.3; PLAN prints every reason (N11).

M3, as built (`plan.py:130-132,156-163`): PLAN compares the intent with the live network, not with the previous intent, so
it refuses when a namespace in the intent is missing, or when a veth, host interface or `lo` in the intent is missing or
has another kind. A **renamed bridge or VXLAN interface** (M3 answer 3) is refused when the planned `+ create` has the
identity of an unexpected device in the same namespace (VXLAN: the same VNI; bridge: the same non-empty set of member
ports): `<kind> <ns>/<new> looks like a rename of <old>: needs rebuild (...)` (`plan.py:200-221`). APPLY would fail
creating it otherwise (the new VXLAN's VNI clashes with the old one). A new device with another identity is planned as
`+ create`, and the old one is reported as `! unexpected`.

### 6.4 PLAN refuses: "policy change needs c3-policy-env-override.diff (C3)" (decided N3; built at M3, `plan.py:471-476`)

Until C3 applies the diff: a C3-area change is needed (or `vx-iot` is re-created, N12) **and** the rendered `policy.env`
values differ from `c3/policy.env`'s (same value comparison as `c4/tests/test_render.sh:55`). If the values are equal,
APPLY calls C3's script as it is. Which branch APPLY takes is set by `C3_POLICY_ENV_SUPPORTED` in `c4/constants.py:80`
(`True` since C3 merged the diff on 2026-12-12; it was `False` before). `c4/tests/test_render_matches_c3.sh` fails if the setting
and C3's `apply.sh` disagree about `POLICY_ENV` (P3). Example (TCP 23 added, `c4/evidence/pipeline-plan.txt`): two
`+ create flow ... tp_dst=23` lines, then the refusal naming `IOT_ALLOWED_TCP_PORTS` with both values.

### 6.5 CHECK and PLAN refuse (decided Q7; built at M3)

`access-policy.implementation: nftables`, until the lecturer answers plan §11 Q3. CHECK step 3/3
(`c4/check_support.py`) rejects it; PLAN refuses it too (`plan.py:106-109`) for an intent that reaches PLAN without
CHECK. The YANG module still accepts `nftables`; RENDER passes it on as `IMPLEMENTATION=nftables` in `apply.env`.

All refusals exit 1 (decided N6).

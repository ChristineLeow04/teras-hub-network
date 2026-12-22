# C3 Integration Contract — Teras Hub

Status: C3 is merged to main (Way 2 chosen, ADR-003; IPv6 stage 1, ADR-011)
First written: 2026-12-02. Updated: 2026-12-22 (IPv6, and what the group decided since)
Owner: huiminn7

## 1. What C3 Did

C3 adds access control to the C2 network, built two ways:
- Way 1: nftables rules on vtep-a and vtep-b
- Way 2: OpenFlow rules in an Open vSwitch bridge (ovs-iot)

Chosen approach: Way 2 with connection tracking (STATEFUL=1)
and fail-mode secure. Reasons: docs/adr/ADR-003-c3-access-control.md

Problems found and fixed:
- A fake VTEP in the underlay (e.g. on R2) could join VNI 1003
  and reach the IoT network. VXLAN has no authentication.
- VXLAN with an unknown VNI was accepted.
- Any traffic (e.g. telnet) worked inside the IoT network.
- A connection sent from source port 554 bypassed stateless
  rules. Only Way 2 with STATEFUL=1 blocks it.
- IPv6 was not covered: the IoT rules dropped all IPv6,
  including neighbour discovery, and VXLAN over IPv6 was not
  checked. Fixed in ADR-011 stage 1 (section 2).

## 2. The Policy

File: c3/policy.env (shell variables, read by both ways).
C4 renders the same keys from the intent into
c4/build/policy.env and passes it as POLICY_ENV (ADR-008).

- VTEP_A_IP=10.62.255.1, VTEP_B_IP=10.62.255.2
  A VTEP only accepts VXLAN from the other VTEP.
- VTEP_A_IP6, VTEP_B_IP6 (optional, unset today)
  While unset, any VXLAN that arrives over IPv6 is dropped.
  Set them only if the tunnels move to IPv6 (ADR-011).
- ALLOWED_VNIS="1001 1002 1003"
  Any other VNI is dropped.
- IOT_ALLOWED_TCP_PORTS="554"
  Inside the IoT network only ARP, ICMP and these TCP ports
  are allowed over IPv4; over IPv6, ICMPv6 (including
  neighbour discovery, types 133-136) and these TCP ports.

## 3. C3 Scripts

Apply / remove:
- c3/way1-nftables/apply.sh, remove.sh
- c3/way2-openflow/apply.sh, remove.sh
  (STATEFUL=1 sh c3/way2-openflow/apply.sh for the chosen setup)

Both apply scripts can be run again safely: the same rules
are written and nothing is duplicated.

Validation:
- c3/tests/test_policy.sh        7 checks, exit code 0 = all pass
                                 (C4's VERIFY reads "PASS: 7")
- c3/tests/test_policy_ipv6.sh   10 checks over IPv6, exit 0 = all
                                 pass; exit 2 if the IoT hosts have
                                 no IPv6 addresses
- c3/tests/attack_sport554.sh    exit code 0 = attack blocked
                                 (TARGET selects IPv4 or IPv6)

Measurement:
- c3/measure/rule_change.sh
- c3/measure/scale.sh

How to run everything: c3/README.md

## 4. Decided With Other Parts

| Item (open on 2026-12-02) | Decided |
|---|---|
| Move c3/policy.env into the intent (C1) | Done: the intent's access-policy; C4 renders policy.env from it, and C3's apply.sh accepts POLICY_ENV (2c179df) |
| Does C4 run apply.sh or send flows itself? | C4 runs C3's apply.sh once per APPLY, only when PLAN shows a C3 change (ADR-008) |
| Drift checks: fail mode secure, no controller | C4's VERIFY checks both on both VTEPs |
| c3_underlay must exist on both VTEPs | C4's PLAN compares the table on each VTEP (c4/build/nft/<vtep>.c3_underlay.json) |
| C2's bridge test fails with Way 2 | C2's test takes IOT_BRIDGE_EXPECTED=ovs-iot (30/30); C4's VERIFY passes it |
| Who restarts OVS automatically (C5) | Not done: C5 chose route recovery instead (ADR-005). An OVS restart stays a possible second fix |

## 5. For C4 (Pipeline)

Apply: STATEFUL=1 sh c3/way2-openflow/apply.sh
       (with POLICY_ENV=/workspace/c4/build/policy.env)
Verify: sh c3/tests/test_policy.sh (must be 7/7)

C4 keeps comparison-only copies of C3's flows and nft rules
(c4/constants.py, c4/build/ovs-iot.flows). Any change to C3's
rules must update those copies in the same change, or
test_render_matches_c3.sh and VERIFY fail (ADR-011 evidence).

## 6. For C5 (Monitoring and Automatic Fix)

Useful measurements:
- Drop counters: ip netns exec vtep-b nft list table inet c3_underlay
  (fake VTEP, unknown VNI and VXLAN-over-IPv6 attempts)
- Flow counters: ovs-ofctl -O OpenFlow13 dump-flows ovs-iot
  (priority=0 drop = blocked IoT traffic)

Possible automatic fix (not built, see section 4):
- If ovs-vswitchd crashes, the IoT network is blocked,
  including the cameras (fails closed). Running
  c3/way2-openflow/apply.sh restarts it and restores the
  flows. Check: ovs-appctl -t ovs-vswitchd version
  (with OVS_RUNDIR=/var/run/c3-ovs/vtep-a or vtep-b)

## 7. For C6 (Security)

Threats C3 found, with evidence in c3/evidence/:
- VXLAN injection from a fake VTEP (policy-before.txt)
- Source-port-554 bypass (attack-way1.txt, attack-way2.txt,
  attack-way2-stateful.txt)
- Fail-open with fail-mode standalone (fail-way2-standalone.txt)
- Defense in depth: rules removed on one VTEP, the other VTEP
  still blocks (fail-way1-flush-vtep-a.txt)
- IPv6 traffic under IPv4-only rules (C6's risk table): the IoT
  policy now covers IPv6 (policy-ipv6-way2.txt, 10/10)

## 8. Known Effects on Other Parts

- Way 2 moves the IoT ports into ovs-iot, so C2's bridge test
  needs IOT_BRIDGE_EXPECTED=ovs-iot (section 4).
- Way 2 turns off TX checksum offload on iot-a0 and iot-b0
  (needed for TCP through userspace OVS).
- OVS runs one instance per VTEP namespace, with files in
  /var/run/c3-ovs/vtep-a and /var/run/c3-ovs/vtep-b.

## 9. Still Open


- ADR-011 stage 2: C2's setup_overlays.sh gives iot-a and iot-b
  their IPv6 addresses (fd00:4962:30::11/64, ::12/64; d042101).
  The intent (DaoPhang) must list them too: until it does, C4's
  PLAN plans to delete both addresses and VERIFY fails.

# C3 — One job, two ways: access control

Owner: hm. Branch: `c3-access-control`.

**The job:** enforce Teras Hub's access-control policy at the VTEPs, built twice:
- **Way 1:** ordinary static rules: `nftables` in the `vtep-a` / `vtep-b` namespaces.
- **Way 2:** OpenFlow: Open vSwitch bridge `ovs-iot` (fail-mode secure) with flow rules.
  Needs `apk add openvswitch ethtool`. Run `way2-openflow/apply.sh` / `remove.sh`.

Then measure both and recommend one (decision record in `docs/adr/`).

**The policy** (`policy.env`, used by both ways):
1. A VTEP accepts VXLAN only from the other VTEP. (VXLAN has no authentication: without this,
   anything in the underlay can inject frames into a tenant network.)
2. A VTEP accepts only the known VNIs 1001, 1002, 1003.
3. Inside the IoT network, only ARP, ICMP and TCP 554 (CCTV video) are allowed.

## Run it (inside the teras-c2 container)

```sh
apk add --no-cache nftables          # once per container
sh /workspace/c2/setup_underlay.sh   # if the topology isn't built yet
sh /workspace/c2/setup_overlays.sh

sh /workspace/c3/tests/test_policy.sh | tee /workspace/c3/evidence/policy-before.txt
sh /workspace/c3/way1-nftables/apply.sh
sh /workspace/c3/tests/test_policy.sh | tee /workspace/c3/evidence/policy-way1.txt
sh /workspace/c2/tests/test_topology.sh   # C2's 30 tests must still pass
sh /workspace/c3/way1-nftables/remove.sh  # back to baseline
```

Expected: **before** rules, 4 PASS / 3 FAIL (telnet in IoT, rogue VTEP, unknown VNI all get
through: that's the gap); **after** Way 1, 7 PASS / 0 FAIL, and C2's tests still 30/30.

## Status
- [x] Policy file, policy test, Way 1 (nftables) scripts
- [x] Baseline + Way 1 evidence (before 4/3, Way 1 7/0, idempotent, rule counters)
- [x] Way 2 (OpenFlow, OVS userspace datapath): 7/0 (`evidence/policy-way2.txt`).
      Note: under Way 2, 2 of C2's 30 tests fail by design (IoT ports moved from br-iot to ovs-iot).
- [ ] Measurements (latency, throughput, rule-change time, scale, failure behaviour)
- [ ] ADRs: job choice, OpenFlow vs P4, recommendation

## AI use
Claude (Anthropic) drafted the first versions of `policy.env`, `tests/test_policy.sh` and
`way1-nftables/*.sh` and `way2-openflow/*.sh`, and explained each rule. hm ran every
test and saved all evidence on our own setup, and reviewed the scripts.

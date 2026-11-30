# C3 — One job, two ways: access control

Owner: hm. Branch: `c3-access-control`.

**The job:** enforce Teras Hub's access-control policy at the VTEPs, built twice:
- **Way 1:** ordinary static rules: `nftables` in the `vtep-a` / `vtep-b` namespaces.
- **Way 2:** OpenFlow: Open vSwitch bridge `ovs-iot` (fail-mode secure) with flow rules.
  Needs `apk add openvswitch ethtool`. Run `way2-openflow/apply.sh` / `remove.sh`.

Then measure both and recommend one.

**Recommendation: Way 2 (OpenFlow) with connection tracking (`STATEFUL=1`) and `fail-mode secure`** — see `docs/adr/ADR-003-c3-access-control.md`.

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

## Results (all measured on our own setup: Docker Desktop, Windows, 28 to 30 Nov 2026)

Raw output for every number is in `evidence/`.

| What we tested | Way 1: nftables | Way 2: OpenFlow (OVS) | Evidence |
|---|---|---|---|
| Policy test (7 checks) | 7/7 | 7/7 (C2 tests 28/30: IoT ports moved to OVS) | `policy-way1.txt`, `policy-way2.txt` |
| Re-running apply changes nothing | yes | yes (`replace-flows`) | `way1-idempotent.txt` |
| Delay, iot-a to iot-b (avg of 50 pings) | 0.17 ms | 2.36 ms | `measure-*-ping.txt` |
| Throughput (iperf3, 10 s) | 23.6 Gbit/s, 8 retransmits | 0.65 Gbit/s, 1057 retransmits | `measure-*-iperf.txt` |
| One-rule change: command time (median of 10) | 9.5 ms | 9.7 ms | `measure-*-rulechange.csv` |
| One-rule change: until in effect (median of 10) | 21 ms (11 to 36) | 16 ms (11 to 22) | `measure-*-rulechange.csv` |
| Throughput with 0 / 1000 extra rules | 24.4 / 5.8 Gbit/s (down 76%) | 0.52 / 0.61 Gbit/s (no drop) | `measure-*-scale.csv` |
| Enforcer crashes | n/a (rules live in the kernel) | fails closed: IoT down, cameras too | `fail-way2-ovs-crash.txt` |
| Controller lost, fail-mode standalone | n/a | **fails open**: OVS adds priority 15790320 NORMAL, telnet gets through | `fail-way2-standalone*.txt` |
| Rules wiped on one VTEP | still enforced by the other VTEP | (same design) | `fail-way1-flush-vtep-a.txt` |
| Attack: connect from source port 554 | **bypassed** | **bypassed** (stateless); **blocked** with `STATEFUL=1` | `attack-*.txt` |

Notes on fairness:
- OVS runs with the **userspace** datapath because Docker Desktop's kernel has no OVS module, so every
  packet leaves the kernel. That explains most of the speed gap; it is not a limit of OpenFlow itself.
- nftables' **bridge** family is also missing from this kernel, so Way 1 filters at the ports' netdev
  ingress hook, where connection tracking is not available. That is why only Way 2 could be made stateful here.

## Status
- [x] Policy file, policy test, Way 1 (nftables) scripts
- [x] Baseline + Way 1 evidence (before 4/3, Way 1 7/0, idempotent, rule counters)
- [x] Way 2 (OpenFlow, OVS userspace datapath): 7/0 (`evidence/policy-way2.txt`).
      Note: under Way 2, 2 of C2's 30 tests fail by design (IoT ports moved from br-iot to ovs-iot).
- [x] Measurements (latency, throughput, rule-change time, scale, failure behaviour, attack)
- [x] Decision record: `docs/adr/ADR-003-c3-access-control.md`

## AI use
Claude (Anthropic) drafted the first versions of `policy.env`, `tests/test_policy.sh` and
`way1-nftables/*.sh` and `way2-openflow/*.sh`, and explained each rule. hm ran every
test and saved all evidence on our own setup, and reviewed the scripts. Claude also helped draft
ADR-003 from hm's results; the recommendation is hm's own decision.

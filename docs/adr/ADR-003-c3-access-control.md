# ADR-003: C3 Access Control, Built Two Ways

- Status: Accepted
- Date: 2026-11-30
- Component: C3 — One job, two ways
- Owner: hm

## Context

Teras Hub's hardest requirement is that no tenant may ever reach the building systems (CCTV,
door access, sensors). In C2 (ADR-002) the IoT network is isolated only because nothing routes
to it. Our baseline test (`c3/evidence/policy-before.txt`, 4 PASS / 3 FAIL) showed that a rogue
VTEP on R2 can join VNI 1003 and reach iot-b (VXLAN has no authentication), and that any traffic,
such as telnet, flows inside the IoT network.

## Decision

1. **Job:** access control, enforced on both VTEPs from one policy file (`c3/policy.env`):
   VXLAN only from the peer VTEP, only VNIs 1001 to 1003, and inside IoT only ARP, ICMP and TCP 554.
2. **Two ways:** Way 1 = nftables; Way 2 = OpenFlow rules in Open vSwitch.
3. **Recommendation:** Way 2 with connection tracking (`STATEFUL=1`) and `fail-mode secure`.
   The underlay checks (peer VTEP, VNI) stay in nftables.

## Alternatives Considered

- **Failover or load balancing as the job:** failover overlaps with C5's automatic fix; load
  balancing has little value for a small building with one main path.
- **Ordinary routing only (C2 baseline) as Way 1:** IoT is isolated only because no route leads
  to it. The baseline test (`c3/evidence/policy-before.txt`, 4 PASS / 3 FAIL) shows this is not
  enough: a fake VTEP joins VNI 1003, and telnet works inside IoT. Routing decides by destination
  only; it cannot check the sending VTEP, the VNI, the protocol or the port. So Way 1 uses static
  firewall rules (nftables), the ordinary-rules way to do access control.
- **P4 instead of OpenFlow:** could check the VNI in the switch itself, but BMv2 ran in
  Codespaces (Week 5), not in our container topology, and is built for correctness, not speed.
- **Way 1 (nftables) as the recommendation:** much faster and simpler, but cannot be stateful
  on our setup (see Evidence).

## Evidence

All measured on our own setup; raw output in `c3/evidence/`, full table in `c3/README.md`.

| | Way 1: nftables | Way 2: OpenFlow |
|---|---|---|
| Policy test | 7/7 | 7/7 |
| Delay / throughput | 0.17 ms / 23.6 Gbit/s | 2.36 ms / 0.65 Gbit/s |
| Throughput, 0 → 1000 extra rules | 24.4 → 5.8 Gbit/s (−76%) | 0.52 → 0.61 Gbit/s (no drop) |
| One-rule change in effect (median) | 21 ms | 16 ms |
| Attack from source port 554 | bypassed | bypassed; **blocked when stateful** |
| Failure | rules wiped on one VTEP: other VTEP still blocks | OVS crash: fails closed; standalone + lost controller: **fails open** |

- Speed does not decide it: 0.65 Gbit/s still carries well over 100 camera streams, and most of
  the gap is the userspace OVS datapath (Docker Desktop has no OVS kernel module).
- Only Way 2 could block the source-port-554 attack: Docker Desktop's kernel lacks nftables'
  bridge family, so Way 1 filters at the netdev ingress hook, where conntrack isn't available.

## Consequences and Trade-offs

- One more daemon per VTEP that can crash: C5 should monitor OVS (`way2-openflow/apply.sh`
  already restarts a crashed `ovs-vswitchd`).
- Fail-open is one setting away: C4's verify step should check `fail_mode=secure` and no
  controller, and treat anything else as drift.
- While Way 2 is applied, 2 of C2's 30 tests fail by design (IoT ports move from `br-iot` to `ovs-iot`).
- **We would switch to Way 1** if the hosts supported stateful nftables on bridged traffic, or if
  IoT traffic needed more than about 0.5 Gbit/s on this platform.

# Teras Hub — C3 One Job, Two Ways

## 1. Overview

This component implements access control for the Teras Hub
programmable-network mini-project.

The same policy is built two ways:
- Way 1: nftables rules on vtep-a and vtep-b
- Way 2: OpenFlow rules in an Open vSwitch bridge (ovs-iot)

It provides:
- A single policy file used by both ways
- Blocking of VXLAN from unknown VTEPs
- Blocking of unknown VNIs
- Only ARP, ICMP and TCP 554 (CCTV) inside the IoT network
- The same policy over IPv6: ICMPv6 (with neighbour
  discovery) and TCP 554 only; VXLAN over IPv6 dropped
  (section 14, ADR-011)
- Automated policy tests and an attack test
- Measurements comparing both ways

Chosen approach: Way 2 with connection tracking and
fail-mode secure. See docs/adr/ADR-003-c3-access-control.md.

## 2. Requirements

- The C2 container (teras-c2) and topology, see c2/README.md
- Linux packages: nftables, openvswitch, ethtool, iperf3,
  coreutils, netcat-openbsd

## 3. Enter the Docker Container

C3 runs in the same container as C2.

From Windows PowerShell, in the project folder:

docker start teras-c2
docker exec -it teras-c2 sh

## 4. Install Required Packages

Inside the Alpine container:

apk add --no-cache nftables openvswitch ethtool iperf3 coreutils netcat-openbsd

Verify:

nft --version
ovs-vsctl --version

## 5. Build the Network

Build the C2 topology first:

sh /workspace/c2/setup_underlay.sh
sh /workspace/c2/setup_overlays.sh
sh /workspace/c2/tests/test_topology.sh

Expected result: PASS: 30, FAIL: 0

## 6. Baseline Test (No Rules)

Execute:

sh /workspace/c3/tests/test_policy.sh

Expected result for the baseline:

PASS: 4
FAIL: 3

The 3 failures show the problem C3 fixes: telnet works inside
the IoT network, a fake VTEP on R2 can reach iot-b, and an
unknown VNI is not dropped.

## 7. Apply Way 1 (nftables)

Execute:

sh /workspace/c3/way1-nftables/apply.sh
sh /workspace/c3/tests/test_policy.sh

Expected result:

PASS: 7
FAIL: 0

Show the rules and counters:

ip netns exec vtep-a nft list ruleset

Remove Way 1:

sh /workspace/c3/way1-nftables/remove.sh

## 8. Apply Way 2 (OpenFlow)

Execute:

STATEFUL=1 sh /workspace/c3/way2-openflow/apply.sh
sh /workspace/c3/tests/test_policy.sh

Expected result:

PASS: 7
FAIL: 0

Without STATEFUL=1, Way 2 uses stateless rules, the same as Way 1.

Show the flows:

OVS_RUNDIR=/var/run/c3-ovs/vtep-a ovs-ofctl -O OpenFlow13 dump-flows ovs-iot

Remove Way 2:

sh /workspace/c3/way2-openflow/remove.sh

NOTE:
While Way 2 is applied, the IoT ports move from br-iot to
ovs-iot. Tell C2's test which bridge to expect, and all 30
pass:

IOT_BRIDGE_EXPECTED=ovs-iot sh /workspace/c2/tests/test_topology.sh

## 9. Attack and Measurements

Run with Way 1 or Way 2 applied:

sh /workspace/c3/tests/attack_sport554.sh
sh /workspace/c3/measure/rule_change.sh way1 10
sh /workspace/c3/measure/scale.sh way1 "0 10 100 1000"

Use way2 instead of way1 when Way 2 is applied.

The attack test may wait up to a minute for port 554 to
become free (TCP TIME_WAIT). This is normal.

## 10. Network Design

Policy file: c3/policy.env

1. A VTEP only accepts VXLAN from the other VTEP
   (10.62.255.1 and 10.62.255.2).
2. A VTEP only accepts VNI 1001, 1002 and 1003.
3. Inside the IoT network (VNI 1003), only ARP, ICMP and
   TCP 554 are allowed.

Rules 1 and 2 use nftables in both ways.
Rule 3 is where Way 1 and Way 2 differ.

## 11. Results

Measured on Docker Desktop (Windows), 28 to 30 Nov 2026.

| Test | Way 1 nftables | Way 2 OpenFlow |
|------|----------------|----------------|
| Policy test | 7/7 | 7/7 |
| IPv6 policy test (section 14) | 10/10 (13 Dec, test copy) | 10/10 (22 Dec, on main) |
| Ping delay (avg of 50) | 0.17 ms | 2.36 ms |
| Throughput (iperf3, 10 s) | 23.6 Gbit/s | 0.65 Gbit/s |
| Throughput, 0 to 1000 extra rules | 24.4 to 5.8 Gbit/s | 0.52 to 0.61 Gbit/s |
| One new rule takes effect (median of 10) | 21 ms | 16 ms |
| Source port 554 attack | gets through | gets through, blocked with STATEFUL=1 |
| OVS crashes | - | IoT blocked (cameras also down) |
| Controller lost + fail-mode standalone | - | policy ignored, telnet gets through |
| Rules deleted on one VTEP | other VTEP still blocks | - |

## 12. Evidence and Architecture

Evidence directory:

c3/evidence/

Architecture Decision Records:

docs/adr/ADR-003-c3-access-control.md (Way 2 chosen)
docs/adr/ADR-011-ipv6-dual-stack.md (IPv6, section 14)

## 13. Limitations

- Docker Desktop has no OVS kernel module, so OVS runs in
  userspace. Most of the speed difference comes from this.
- Docker Desktop has no nftables bridge filtering, so Way 1
  filters at port ingress, where connection tracking does
  not work. Way 1 cannot block the source port 554 attack.
- The fake VTEP and unknown VNI tests only target vtep-b.
- Way 2 must stay in fail-mode secure. C4's VERIFY checks
  this on both VTEPs (fail mode secure, no controller).

## 14. IPv6 (ADR-011, stage 1)

Tenant hosts also have IPv6 addresses from fd00:4962::/32.
An access policy that only covers IPv4 would let IPv6
through, so both ways apply the same policy to IPv6:

1. Inside the IoT network: ICMPv6 and TCP 554 only.
   Neighbour discovery (ICMPv6 types 133-136) does ARP's job
   for IPv6, so Way 2 allows it before connection tracking.
2. The tunnels stay on IPv4. Any VXLAN that arrives over IPv6
   is dropped. If the tunnels move to IPv6 later, set
   VTEP_A_IP6 and VTEP_B_IP6 in c3/policy.env and only the
   peer VTEP is accepted.

C2's setup_overlays.sh gives the IoT hosts their IPv6
addresses (fd00:4962:30::11 and ::12, ADR-011 stage 2).

Execute:

sh /workspace/c3/tests/test_policy_ipv6.sh

Expected result:

PASS: 10
FAIL: 0

The IPv6 checks are a separate script, because C4's VERIFY
reads "PASS: 7" from test_policy.sh.

Evidence: c3/evidence/policy-ipv6-way2.txt (Way 2 stateful,
main d042101: IPv4 7/7, IPv6 10/10). With C3's rules before
this change, the IPv6 test gave 6/10 (ADR-011).

## 15. AI Use

We used Claude (Anthropic). It wrote the first versions of
the scripts in c3/ (policy file, tests, apply/remove scripts
for both ways and the measurement scripts), explained how
each rule works, and helped draft this README and ADR-003.
Claude Code (Anthropic) drafted the IPv6 rules and
test_policy_ipv6.sh (ADR-011), ran the IPv6 evidence test,
and drafted section 14.
We ran every test on our own setup, saved all evidence,
checked the scripts, and chose the approach.

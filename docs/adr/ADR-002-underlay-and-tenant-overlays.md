# ADR-002: Routed Underlay and Isolated VXLAN Tenant Overlays

- Status: Accepted for C2 prototype
- Date: 2026-11-25
- Component: C2 — Underlay and Tenants
- Project: Teras Hub Network

## Context

Teras Hub requires network connectivity for a software start-up,
a university research group, and building IoT systems.

The start-up and research tenants use overlapping IPv4 addresses.
Their traffic must remain isolated, and neither tenant should
be able to access the building IoT network.

The network must also provide a backup underlay path.

## Decision

Use Linux network namespaces, virtual Ethernet pairs, Linux
bridges, and VXLAN to implement the network prototype.

The routed underlay consists of two VTEPs and two routers:

- VTEP A: 10.62.255.1/32
- VTEP B: 10.62.255.2/32
- Primary path: R1, route metric 100
- Backup path: R2, route metric 200

Each tenant has a dedicated Linux bridge and VXLAN VNI:

| Tenant | VNI | Bridge | Subnet |
|---|---|---|---|
| Software start-up | 1001 | br-st | 10.62.10.0/24 |
| University research | 1002 | br-rs | 10.62.10.0/24 |
| Building IoT | 1003 | br-iot | 10.62.30.0/24 |

The VXLAN tunnels use UDP port 4789 and stable VTEP
loopback addresses.

Start-up and research addresses overlap intentionally.
Separate network namespaces, bridges, and VXLAN VNIs
maintain independent Layer 2 forwarding domains.

## Alternatives Considered

### Alternative 1: A single shared Layer 2 network

Rejected because overlapping tenant addresses would
create conflicts and would not provide adequate isolation.

### Alternative 2: Separate physical networks

Would provide physical separation but require additional
hardware and offer less flexibility for this prototype.

### Alternative 3: Separate network namespaces and VXLAN overlays

Selected because they support overlapping tenant addresses,
logical isolation, and deployment over a shared routed underlay.

## Evidence

The C2 prototype was implemented and tested using:

- c2/setup_underlay.sh
- c2/setup_overlays.sh
- c2/cleanup_topology.sh
- c2/tests/test_topology.sh

Supporting evidence files:

- c2/evidence/underlay-baseline.txt
- c2/evidence/tenant-validation.txt
- c2/evidence/backup-path-test.txt
- c2/evidence/clean-rebuild.txt
- c2/evidence/automated-tests.txt

Observed results:

1. All three VXLAN tenant overlays achieved successful
   bidirectional connectivity.
2. Start-up and research successfully reused the
   10.62.10.0/24 subnet.
3. Disconnecting research-b interrupted research traffic
   without interrupting start-up connectivity.
4. Start-up and research could not reach the building IoT
   subnet under the tested routing configuration.
5. All three tenant overlays remained reachable during a
   controlled manual switch to backup router R2.
6. The complete topology was rebuilt successfully from
   an empty network namespace environment.
7. Automated topology validation reported 30 PASS and
   0 FAIL.

## Consequences and Trade-offs

### Benefits

- Supports overlapping IPv4 addresses between tenants.
- Provides distinct Layer 2 forwarding domains.
- Supports multiple tenant overlays over shared infrastructure.
- Includes an independently tested backup underlay path.
- Can be recreated using setup scripts.
- Includes automated validation checks.

### Limitations

- Failover through R2 has been verified through manual
  route changes, not automatic failure detection.
- Baseline IoT isolation currently relies on separate
  forwarding domains and the absence of cross-tenant routes.
- Explicit security enforcement requires additional work.
- The setup scripts are repeatable bootstrap scripts,
  not the final C4 no-write idempotent API pipeline.
- Full reproducibility from a fresh Docker container
  still requires verification.
- MTU and larger-packet behavior require further testing.

## Follow-up Actions

1. Implement and test bounded automatic path recovery
   in coordination with C4 and C5.
2. Strengthen isolation tests and coordinate protection
   with C6.
3. Verify MTU behavior and larger packets.
4. Integrate C2 network configuration into the group's
   validated configuration pipeline.
5. Record fresh-container deployment prerequisites.

## What Would Make Us Change the Decision

We would reconsider the current routed underlay and isolated VXLAN
tenant design if testing reveals cross-tenant traffic leakage,
address conflicts between Startup and Research, or failure to meet
agreed performance, MTU, or availability requirements.

We would reconsider the IPv4-only underlay if the team approves
full IPv6 underlay support through ADR-011, provided C1, C3 and
C4 can support and verify the corresponding changes.

The current tenant-only IPv6 approach remains appropriate because
Startup and Research can communicate within their own VXLAN networks
while keeping overlapping addresses isolated. Our tests confirmed
IPv6 connectivity and correct tenant MAC identities. C4 VERIFY
passed all 10 checks.

We would enable IPv6 for Building IoT only after C3 supports
ICMPv6 neighbour discovery and the required IPv6 TCP port 554
policy, with corresponding approved changes in the C1 intent.

We would also reconsider duplicate IPv6 declarations in C2
bootstrap if C1 changes its addressing or an intent-driven
bootstrap mechanism becomes available.

Any future design change should be supported by reproducible
tests, updated documentation, and agreement among component owners.

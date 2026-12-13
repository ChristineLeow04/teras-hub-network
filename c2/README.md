# Teras Hub — C2 Underlay and Tenants

## 1. Overview

This component implements the network infrastructure
for the Teras Hub programmable-network mini-project.

It provides:
- Two VXLAN tunnel endpoints (VTEP A and VTEP B)
- A primary routed underlay path through R1
- A backup routed underlay path through R2
- Three logically separated VXLAN tenant networks
- Overlapping IPv4 addresses for Startup and Research
- Automated topology and connectivity checks
- Read-only underlay health monitoring

## 2. Requirements

- Windows with Docker Desktop
- Linux containers enabled
- Docker image: alpine:3.20
- A privileged container
- Docker bind mount for the project repository

The container uses Docker bridge networking.

## 3. Create the Docker Container

From Windows PowerShell, navigate to the project:

cd D:\WIC2005\teras-hub

Create the container:

docker run -dit --name teras-c2 --privileged `
  --network bridge `
  -v "${PWD}:/workspace" `
  -w /workspace `
  alpine:3.20 sh

Enter the container:

docker exec -it teras-c2 sh

NOTE:
If a container named teras-c2 already exists,
start or enter it instead of creating another one.

## 4. Install Required Packages

Inside the Alpine container:

apk add --no-cache iproute2 iputils tcpdump bash

Verify:

ip -V
ping -V

## 5. Build the Network

Inside the container:

sh /workspace/c2/setup_underlay.sh
sh /workspace/c2/setup_overlays.sh

Verify namespace creation:

ip netns list

Expected namespace count: 10

## 6. Run Automated Tests

Execute:

sh /workspace/c2/tests/test_topology.sh

Expected result for the tested implementation:

PASS: 30
FAIL: 0

The tests cover namespace creation, underlay
connectivity, tenant connectivity, overlapping IPs,
bridge membership, VXLAN VNIs, and baseline IoT isolation.

## 7. Check Underlay Health

Execute:

sh /workspace/c2/tests/check_underlay_health.sh

This monitors four underlay connections:
- R1 to VTEP A
- R1 to VTEP B
- R2 to VTEP A
- R2 to VTEP B

The script is read-only. It does not perform
automatic route repair or automatic failover.

## 8. Network Design

VTEP loopback addresses:
- VTEP A: 10.62.255.1/32
- VTEP B: 10.62.255.2/32

Primary path: R1, route metric 100
Backup path: R2, route metric 200

Tenant overlays:

| Tenant | VNI | Subnet |
|--------|-----|--------|
| Startup | 1001 | 10.62.10.0/24 |
| Research | 1002 | 10.62.10.0/24 |
| Building IoT | 1003 | 10.62.30.0/24 |

Startup and Research intentionally reuse
the same IPv4 subnet.

Separate namespaces, Linux bridges, and
VXLAN VNIs provide logical isolation.

Tenant-side MTU: 1450 bytes
VXLAN UDP port: 4789

## 9. Stop and Restart

Project files are preserved through the
Windows-to-container bind mount.

The network namespace state should not be
assumed to survive a container restart.

To restart an existing stopped container
from PowerShell:

docker start teras-c2
docker exec -it teras-c2 sh

If old namespaces remain, clean the topology:

sh /workspace/c2/cleanup_topology.sh

Check that no C2 namespaces remain:

ip netns list

Rebuild the topology:

sh /workspace/c2/setup_underlay.sh
sh /workspace/c2/setup_overlays.sh

Run the automated tests again:

sh /workspace/c2/tests/test_topology.sh

Do not run cleanup while another component
is actively using the C2 topology.

## 10. Evidence and Architecture

Evidence directory:

c2/evidence/

Integration contract:

c2/INTEGRATION.md

Architecture Decision Record:

docs/adr/ADR-002-underlay-and-tenant-overlays.md

## 11. Limitations

- Backup-route switchover has been tested manually.
- Automatic failure detection and route repair
  are not yet integrated.
- Link-health checks are not complete end-to-end
  path-health checks.
- IoT isolation tests currently demonstrate
  baseline routing isolation, not full firewall policy.
- C4 API integration and C5 bounded remediation
  require further group integration and testing.

## 12. Tenant-only IPv6 Support

C2 bootstrap now configures IPv6 addresses for the Startup and
Research tenants, following the approved C1 intent.

| Host | Interface | IPv6 address |
|---|---|---|
| startup-a | st-a0 | fd00:4962:10::11/64 |
| startup-b | st-b0 | fd00:4962:10::12/64 |
| research-a | rs-a0 | fd00:4962:10::11/64 |
| research-b | rs-b0 | fd00:4962:10::12/64 |

Startup and Research deliberately share the same IPv4 and IPv6
addresses. Their separate namespaces, bridges and VXLAN VNIs
provide tenant isolation.

The IPv4 underlay remains unchanged:
- R1 primary route metric: 100
- R2 backup route metric: 200
- VXLAN UDP port: 4789
- Tenant MTU: 1450
- VXLAN VNIs: 1001, 1002 and 1003

Building IoT IPv6 remains deferred until C3 supports IPv6
neighbour discovery and the required IPv6 TCP 554 policy,
followed by an approved C1 intent update.

### IPv6 Verification Results

The implementation was tested on 13 December 2026 using
a separate Docker container, teras-c4-christine.

Results:
- All four tenant IPv6 addresses were assigned correctly.
- Startup IPv6 connectivity: 0% packet loss.
- Research IPv6 connectivity: 0% packet loss.
- IPv6 tenant connectivity tests: 4 PASS, 0 FAIL.
- IPv4/IPv6 MAC-based tenant isolation: 8 PASS, 0 FAIL.
- C2 topology tests: 30 PASS, 0 FAIL.
- C2 underlay health: 4 healthy links.
- C3 policy tests: 7 PASS, 0 FAIL.
- C4 VERIFY: 10 checks passed.
- C4 PLAN: 134 resources unchanged, 0 changes.
- C4 APPLY: nothing to apply.

These results demonstrate connectivity within the two IPv6
tenants and isolation for the tested IPv4 and IPv6 traffic.
The MAC-based tests verify that responses come from hosts
within the correct tenant rather than the other tenant
using overlapping addresses.

### Integration with C4

C2 sets up the initial IPv6 addresses during bootstrap.
C4 remains responsible for subsequent intent-driven changes.

Since C2 bootstrap configures the addresses already declared
in the C1 intent, C4 PLAN recognizes them as unchanged.
The tested APPLY operation required no additional writes.

To reproduce the verification, from Git Bash in the repo root:

    CONTAINER=teras-c4-christine bash c4/bootstrap.sh
    CONTAINER=teras-c4-christine bash c4/pipeline.sh apply
    CONTAINER=teras-c4-christine bash c4/pipeline.sh verify

Use a separate C4-managed container name to avoid replacing
a teammate's test environment.

### AI Use

OpenAI ChatGPT provided implementation guidance, commands
and documentation assistance. OpenAI Codex prepared a proposed
implementation for manual review. The C2 owner manually
applied the changes and executed the Docker verification tests.

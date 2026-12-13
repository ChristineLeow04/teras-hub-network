# C2 Integration Contract — Teras Hub

Status: Proposed
Date: 2026-11-25

## 1. Network Topology

Namespaces:
- VTEPs: vtep-a, vtep-b
- Routers: r1, r2
- Startup: startup-a, startup-b
- Research: research-a, research-b
- Building IoT: iot-a, iot-b

Underlay:
- VTEP A loopback: 10.62.255.1/32
- VTEP B loopback: 10.62.255.2/32
- Primary router: R1
- Backup router: R2

Tenant overlays:
- Startup: VNI 1001, br-st, 10.62.10.0/24
- Research: VNI 1002, br-rs, 10.62.10.0/24
- Building IoT: VNI 1003, br-iot, 10.62.30.0/24

## 2. C2 Scripts

Setup:
- c2/setup_underlay.sh
- c2/setup_overlays.sh

Cleanup:
- c2/cleanup_topology.sh

Validation:
- c2/tests/test_topology.sh

Health:
- c2/tests/check_underlay_health.sh

The setup scripts are development bootstrap scripts.
They do not implement the C4 API pipeline.

## 3. Read-only Health Information

The C2 health-check script reports:
- R1 link to VTEP A
- R1 link to VTEP B
- R2 link to VTEP A
- R2 link to VTEP B

Each check reports HEALTHY or UNHEALTHY.

Current limitations:
- Output is human-readable, not JSON.
- Individual link checks do not guarantee complete
  end-to-end path health.
- The script does not modify network state.

## 4. Route Configuration for C4

VTEP A destination:
10.62.255.2/32

Primary:
via 10.62.0.2, metric 100

Backup:
via 10.62.0.10, metric 200

VTEP B destination:
10.62.255.1/32

Primary:
via 10.62.0.5, metric 100

Backup:
via 10.62.0.13, metric 200

C4 should be the only automated writer responsible
for approved route configuration changes.

Changes must follow:
Validate -> Plan -> Apply -> Verify.

Repeated application of the same desired configuration
must not produce unnecessary writes.

## 5. Proposed C5 Recovery Policy

Monitor the primary and backup underlay paths.

If R1 is persistently unhealthy:
1. Confirm R2 is a viable backup.
2. Apply a retry limit and cooldown.
3. Request an approved route change through C4.
4. Verify connectivity after applying the change.
5. Record the outcome and avoid repeated uncontrolled fixes.

If R2 is unhealthy:
- Do not automatically switch traffic to R2.
- Report the degraded backup condition.

If both paths are unhealthy:
- Raise a critical alert.
- Avoid an unverified route change.

Automatic failover is not yet implemented.

## 6. Verification

Current automated test result:
PASS: 30
FAIL: 0

Evidence:
- c2/evidence/automated-tests.txt
- c2/evidence/backup-path-test.txt
- c2/evidence/r1-link-failure.txt
- c2/evidence/r2-link-failure.txt
- c2/evidence/health-detection.txt

## 7. Integration Items to Agree

- Shared configuration format and YANG fields.
- API endpoints for route planning and application.
- Machine-readable health metrics.
- Approved route-change scope and rollback behavior.
- Monitoring intervals, retry limits and cooldown.
- End-to-end verification and failure handling.

## 8. Tenant-only IPv6 Integration

C2 bootstrap configures the following IPv6 host addresses
from the approved C1 intent:

| Tenant | Host A | Host B |
|---|---|---|
| Startup | fd00:4962:10::11/64 | fd00:4962:10::12/64 |
| Research | fd00:4962:10::11/64 | fd00:4962:10::12/64 |

Startup uses VNI 1001 and Research uses VNI 1002.
Their overlapping addresses remain isolated through separate
network namespaces, bridges and VXLAN interfaces.

The VXLAN underlay remains IPv4-only. Existing R1 and R2
routes retain their metrics of 100 and 200 respectively.

Building IoT IPv6 is deferred pending C3 policy support
and a corresponding approved C1 intent update.

### C4 Configuration Ownership

C2 scripts perform initial network provisioning during bootstrap.
C4 remains responsible for subsequent intent-driven changes.

On 13 December 2026, C2 bootstrap and C3 Way 2 were applied
successfully in the separate teras-c4-christine container.

C4 PLAN reported:
- 134 resources unchanged
- 0 to create
- 0 to update
- 0 to delete
- 0 unexpected

C4 APPLY reported:
- Nothing to apply
- No write commands executed

C4 VERIFY reported:
- 10 checks passed
- C2 topology: 30 passed, 0 failed
- Underlay health: 4 healthy links
- IPv6 tenant connectivity: 4 passed, 0 failed
- IPv4/IPv6 MAC-based isolation: 8 passed, 0 failed

These results confirm convergence for the tested configuration.

### Reproduction

From Git Bash in the repository root:

    CONTAINER=teras-c4-christine bash c4/bootstrap.sh
    CONTAINER=teras-c4-christine bash c4/pipeline.sh apply
    CONTAINER=teras-c4-christine bash c4/pipeline.sh verify

Do not rerun the C2 overlay setup script on a live topology
after C3 Way 2 has moved IoT interfaces to ovs-iot.
Use the C4 pipeline for subsequent approved changes.

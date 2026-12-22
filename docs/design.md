# Teras Hub Programmable Network: Group Design

| | |
|---|---|
| Course | WIC2005 Mini-Project |
| Client | Teras Hub, co-working building, Cyberjaya |
| Address blocks | `10.62.0.0/16` (in use), `fd00:4962::/32` (planned, section 11) |
| Status | C1 to C6 built; integration and merge in progress |
| Decision records | [docs/adr/](adr/) |

---

## 1. Problem

Teras Hub has three tenants on one building network:

| Tenant | Who | Need |
|---|---|---|
| startup | Software start-up | Own private network |
| research | University research group | Own private network, **same IP addresses as startup** |
| building-iot | Building systems (CCTV) | **No tenant may reach it**; only camera traffic inside |

The network must keep working if one path fails, and every change must be safe, checked and repeatable.

## 2. Design goals

1. **One source of truth.** The desired network lives in one intent file in Git. Nothing is changed by hand.
2. **Bad intent never reaches the network.** It is rejected by a schema before any change.
3. **Isolation.** Each tenant has its own overlay; shared addresses do not clash.
4. **Resilience.** A primary and a backup path; one bounded automatic fix.
5. **Security.** Only known VTEPs and VNIs are accepted; the IoT network fails closed.
6. **Repeatable.** Running a change twice changes nothing; the whole network rebuilds from the repository.

## 3. Architecture

```mermaid
flowchart TB
    subgraph REPO["Git repository: single source of truth"]
        INTENT["C1 intent<br/>c1/intent/teras-hub.yaml"]
        SCHEMA["C1 schema<br/>YANG model + 7 semantic rules"]
    end

    subgraph PIPE["C4 safe change pipeline, container teras-c4"]
        direction LR
        CHECK["CHECK<br/>reject bad intent"] --> RENDER["RENDER<br/>build files"] --> PLAN["PLAN<br/>live vs build,<br/>read-only"] --> APPLY["APPLY<br/>only what differs"] --> VERIFY["VERIFY<br/>all tests,<br/>PLAN = 0"]
        DRIFT["DRIFT<br/>report hand changes"]
    end

    subgraph NET["C2 network"]
        UNDER["Underlay<br/>vtep-a, vtep-b, r1, r2"]
        OVER["Overlays<br/>VXLAN 1001, 1002, 1003"]
    end

    subgraph AC["C3 access control"]
        NFT["nftables<br/>VTEP peers and VNIs"]
        OVS["OpenFlow ovs-iot<br/>IoT policy, stateful"]
    end

    MON["C5 monitoring<br/>link health, packet loss,<br/>one bounded repair"]
    SEC["C6 security<br/>threat list,<br/>credential check"]

    INTENT --> CHECK
    SCHEMA --> CHECK
    APPLY -- "C2 area" --> NET
    APPLY -- "C3 area: c3 apply.sh" --> AC
    AC -. "enforced on VTEPs" .-> NET
    NET -. "live state" .-> PLAN
    NET -. "live state" .-> DRIFT
    NET -. "measured by" .-> MON
    MON -- "repair request" --> PLAN
    SEC -. "protects" .-> REPO
```

| Part | Role in the design | Owner | Folder |
|---|---|---|---|
| C1 Intent with a schema | Defines the desired network and rejects bad intent | DaoPhang | [c1/](../c1/) |
| C2 Underlay and tenants | Builds the routed underlay and one overlay per tenant | ChristineLeow04 | [c2/](../c2/) |
| C3 One job, two ways | Access control, built with nftables and with OpenFlow | huiminn7 | [c3/](../c3/) |
| C4 Safe change pipeline | The only way changes reach the network | DaoPhang | [c4/](../c4/) |
| C5 Monitoring and one fix | Measures health; repairs one fault through C4 | angelim15 | [c5/](../c5/) |
| C6 Security | Threat analysis and a protection | angelim15 | [c6/](../c6/) |

## 4. Network (C2)

```mermaid
flowchart LR
    subgraph A["vtep-a, lo 10.62.255.1"]
        SA["startup-a<br/>10.62.10.11"]
        RA["research-a<br/>10.62.10.11"]
        IA["iot-a<br/>10.62.30.11"]
    end
    subgraph B["vtep-b, lo 10.62.255.2"]
        SB["startup-b<br/>10.62.10.12"]
        RB["research-b<br/>10.62.10.12"]
        IB["iot-b<br/>10.62.30.12"]
    end
    R1(("r1<br/>primary<br/>metric 100"))
    R2(("r2<br/>backup<br/>metric 200"))
    A -- "10.62.0.0/30" --- R1 -- "10.62.0.4/30" --- B
    A -- "10.62.0.8/30" --- R2 -- "10.62.0.12/30" --- B
```

| Tenant | VNI | Bridge | Hosts | Notes |
|---|---|---|---|---|
| startup | 1001 | `br-st` | `10.62.10.11`, `.12` /24 | |
| research | 1002 | `br-rs` | `10.62.10.11`, `.12` /24 | Same addresses as startup; separate VNI keeps them apart |
| building-iot | 1003 | `br-iot` / `ovs-iot` | `10.62.30.11`, `.12` /24 | Moved into OVS when C3 Way 2 is applied |

- VXLAN on UDP 4789, MTU 1450, between the VTEP loopbacks.
- Both routes are installed at once; the lower metric (r1) is used. If the r1 route is removed, traffic uses r2.
  Detecting a failed r1 link is C5's job (section 7).
- Emulated with Linux network namespaces in one privileged Docker container.

## 5. Access control (C3)

| Rule | Where | Way 1 (nftables) | Way 2 (OpenFlow, chosen) |
|---|---|---|---|
| VXLAN only from the other VTEP | each VTEP | nft `inet c3_underlay` | same nft table |
| Only VNI 1001, 1002, 1003 | each VTEP | nft `inet c3_underlay` | same nft table |
| IoT: only ARP, ICMP, TCP 554 | IoT ports | nft rules at port ingress | OVS `ovs-iot` flows with connection tracking |

| Measurement | Way 1 | Way 2 |
|---|---|---|
| Policy test | 7/7 | 7/7 |
| Ping delay (avg of 50) | 0.17 ms | 2.36 ms |
| Throughput (iperf3) | 23.6 Gbit/s | 0.65 Gbit/s |
| New rule takes effect (median) | 21 ms | 16 ms |
| Source-port-554 attack | gets through | **blocked** (stateful) |

**Choice: Way 2, stateful, fail-mode secure.** Only it blocks the source-port-554 attack. Its lower speed comes
mostly from the userspace OVS datapath on Docker Desktop. If OVS fails, the IoT network is closed, not open.
Details: [ADR-003](adr/ADR-003-c3-access-control.md).

## 6. Change pipeline (C1 and C4)

| Stage | Does | Stops when |
|---|---|---|
| CHECK | Validates the intent with the YANG model and 7 semantic rules | intent is invalid (network untouched) |
| RENDER | Turns the intent into build files in `c4/build/` | |
| PLAN | Compares build files with the live network, read-only | a change cannot be applied safely |
| APPLY | Changes only what PLAN found; only from committed intent | a command fails |
| VERIFY | Runs C2 and C3 tests, OVS checks, then PLAN must show 0 changes | any test fails |
| DRIFT | Reports changes made by hand; never writes | |

- **One writer per area.** C4 writes the C2 area (routes, addresses, bridges, VXLAN). For the C3 area it calls
  `c3/way2-openflow/apply.sh` once, so the security policy has one copy that writes
  ([ADR-008](adr/ADR-008-c4-who-writes-the-c3-area.md)).
- **Drift is reported, not auto-corrected**; one apply fixes it ([ADR-009](adr/ADR-009-c4-drift-is-report-only.md)).

## 7. Monitoring and automatic fix (C5)

- [C5](../c5/README.md) counts healthy links on r1 and r2 and measures IPv4 and IPv6 packet loss between startup hosts.
- With both r1 links healthy and 100% IPv4 loss, C5 requests a C4 plan.
- With `--apply`, C5 restores the missing r1 route to VTEP A and runs VERIFY. It allows one attempt per run and refuses plans with other changes ([ADR-005](adr/ADR-005-c5-route-recovery.md)).

## 8. Security (C6)

| Threat | Type | Damage | Protection |
|---|---|---|---|
| A tenant reaches the IoT network | Attacker | CCTV viewed, building devices reached | C3 policy, C2 isolation tests |
| Fake VTEP injects VXLAN into VNI 1003 | Attacker | Joins the IoT network from the underlay | C3 nft VTEP-peer rule |
| IoT switch set to fail-mode standalone | Mistake | Policy ignored, IoT network open | YANG rejects it; VERIFY and DRIFT check it |
| Password or token committed to Git | Leaked credential | Someone could use the credential with its permissions | C6 pre-commit check ([ADR-006](adr/ADR-006-c6-credential-check.md)) |
| [C4 API token exposed in a public repository](../c6/README.md) | Leaked credential | Unauthorised access to network plans or early execution of an approved change | Short-lived tokens, roles, host approval, revocation and audit logging ([ADR-012](adr/ADR-012-curveball-leaked-api-token.md)) |

## 9. How the design meets the brief

| Brief requirement | Met by | Status |
|---|---|---|
| Desired state in files, checked by our own YANG model | C1 intent + YANG, 31/31 schema and 11/11 semantic tests | Done |
| Building network with a backup path | C2: r1 primary, r2 backup | Done |
| Each tenant in its own overlay, shared addresses | C2: VNI 1001/1002/1003, startup and research share IPs | Done |
| Test that tenants cannot reach each other | C2 topology test, 30/30 | Done |
| One job built two ways, measured, one recommended | C3: nftables vs OpenFlow, ADR-003 | Done |
| check → plan → apply → verify | C4 pipeline | Done |
| Apply **through an API** | C4 checks the token role and host approval ([ADR-012](adr/ADR-012-curveball-leaked-api-token.md)) | [Demonstrated](../c4/evidence/curveball-leaked-token.txt) |
| Running twice changes nothing | C4: second apply = nothing to apply | Done |
| Hand changes detected | C4 DRIFT: 14 kinds of hand change | Done |
| Bad intent rejected | C1 CHECK | Done |
| Rebuild from the repository | `c4/bootstrap.sh`, tested from a fresh clone | Done |
| ≥2 measurements, displayed | C5: link health, packet loss | Done |
| One automatic fix with limits | C5: one bounded R1 route repair | Done |
| Threat list with damage, ≥1 protection shown | C6 + C3 threats, credential check | Done |
| Address blocks `10.NN.0.0/16` **and** `fd00:NNNN::/32` (ours: `10.62.0.0/16`, `fd00:4962::/32`) | IPv4 done; IPv6 dual-stack | **Planned** (section 11) |
| ≥6 ADRs, one per part | [Decision records](adr/) | Done |

## 10. Decision records

| ADR | Part | Decision |
|---|---|---|
| [001](adr/ADR-001-c1-schema-approach.md) | C1 | Our own YANG module, checked with libyang in the pipeline image |
| [002](adr/ADR-002-underlay-and-tenant-overlays.md) | C2 | Routed underlay with isolated VXLAN tenant overlays |
| [003](adr/ADR-003-c3-access-control.md) | C3 | Access control with OpenFlow, stateful, fail-mode secure |
| [004](adr/ADR-004-c4-where-the-pipeline-runs.md) | C4 | Pipeline runs in its own container, started from the host |
| [005](adr/ADR-005-c5-route-recovery.md) | C5 | Restore a missing R1 route through C4, at most once |
| [006](adr/ADR-006-c6-credential-check.md) | C6 | Check for credentials before every commit |
| [007](adr/ADR-007-c1-underlay-links-model.md) | C1 | Model links in the intent, derive routes |
| [008](adr/ADR-008-c4-who-writes-the-c3-area.md) | C4 | C4 writes the C2 area; C3's script writes the C3 area |
| [009](adr/ADR-009-c4-drift-is-report-only.md) | C4 | Drift is reported, not auto-corrected |
| [011](adr/ADR-011-ipv6-dual-stack.md) | C1–C6 | Proposed extension of IPv6 support to the underlay and VXLAN |
| [012](adr/ADR-012-curveball-leaked-api-token.md) | C4, C1, C6 | Limit and audit API access after a token leak |

## 11. Next work

### IPv6 dual-stack in every part

Our IPv6 block is `fd00:4962::/32` (4962 = lowest matric number in the group). Same shape as IPv4:

| Object | IPv4 | IPv6 (planned) |
|---|---|---|
| VTEP loopbacks | `10.62.255.1`, `.2` | `fd00:4962:ff::1`, `::2` /128 |
| Underlay links | `10.62.0.0/30` … `.12/30` | `fd00:4962:0:1::/64` … `:0:4::/64` |
| startup and research (shared) | `10.62.10.11`, `.12` | `fd00:4962:10::11`, `::12` /64 |
| building-iot | `10.62.30.11`, `.12` | `fd00:4962:30::11`, `::12` /64 |

| Part | Change |
|---|---|
| C1 | IPv6 types in YANG; every address inside `fd00:4962::/32` |
| C2 | IPv6 addresses and routes (same metrics); IPv6 connectivity and isolation tests |
| C3 | IoT allows ICMPv6 and TCP 554 over IPv6 only; nft `ip6` rules; tests and attacks over IPv6 |
| C4 | Every stage handles IPv6 addresses and routes |
| C5 | [IPv4 and IPv6 packet loss](../c5/evidence/ipv6-monitoring.txt) measured between startup hosts |
| C6 | IPv6 bypass risk recorded. [Isolation test](../c6/evidence/ipv6-tenant-isolation.txt) covers startup and research. |

A new ADR compares IPv4 only, tenants-only IPv6 and full dual-stack.

### C4 API after the Week 10 incident

| Method and path | Does |
|---|---|
| `POST /api/v1/auth/token` | Issue a 15-minute bearer token for the client's role |
| `GET /api/v1/plan` | Show what would change |
| `POST /api/v1/apply` | Apply the host-approved commit (`netops` only) |
| `GET /api/v1/verify` | Run the pipeline verification checks |
| `GET /api/v1/drift` | Compare the live network with the host-approved intent |

Both `viewer` and `netops` can run PLAN, VERIFY and DRIFT. The [C6 threat register](../c6/README.md) covers token exposure, revocation and audit logging. C5 uses the C4 command line for its limited route repair, outside these API controls.

### Integration

Merge order: PR #7 (C3 `POLICY_ENV`) → PR #6 (C2 bridge test) → `c1-c4` → PR #5 (C5, C6) → this branch.
After the merge, VERIFY must pass with no known failures.

## 12. Known limits

- Docker Desktop has no OVS kernel module, so OpenFlow runs in userspace and is slower.
- C3's fake-VTEP and unknown-VNI tests attack vtep-b only.
- Each C3 apply resets the nft drop counters; C5 must not read this as attacks stopping.
- The C6 credential check is enabled per clone and covers common patterns only.

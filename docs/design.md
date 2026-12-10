# Teras Hub — One-Page Design

Group design for the WIC2005 mini-project. Address block `10.62.0.0/16`.
Each part's full design is in its own folder (`c1/` to `c6/`); decisions are in [docs/adr/](adr/).

## Diagram

```mermaid
flowchart TB
    subgraph REPO["Git repository: single source of truth"]
        INTENT["C1 Intent<br/>c1/intent/teras-hub.yaml"]
        YANG["C1 Schema<br/>teras-hub-intent.yang<br/>+ semantic_check.py"]
    end

    subgraph PIPE["C4 Safe change pipeline (bash c4/pipeline.sh, container teras-c4)"]
        direction LR
        CHECK["CHECK<br/>YANG + semantic rules<br/>bad intent stops here"] --> RENDER["RENDER<br/>c4/build/"] --> PLAN["PLAN<br/>live vs build<br/>read-only"] --> APPLY["APPLY<br/>only what differs"] --> VERIFY["VERIFY<br/>C2 + C3 tests,<br/>OVS checks, PLAN = 0"]
        DRIFT["DRIFT<br/>hand changes,<br/>report only"]
    end

    subgraph NET["Live network (C2): 10 Linux namespaces"]
        direction LR
        VA["vtep-a<br/>10.62.255.1"]
        VB["vtep-b<br/>10.62.255.2"]
        R1["r1<br/>primary, metric 100"]
        R2["r2<br/>backup, metric 200"]
        VA --- R1 --- VB
        VA --- R2 --- VB
        TEN["VXLAN tenants (UDP 4789, MTU 1450)<br/>startup VNI 1001 | research VNI 1002 (same IPs 10.62.10.11/.12)<br/>building-iot VNI 1003 (10.62.30.11/.12)"]
    end

    subgraph SEC["C3 Access control (Way 2 chosen)"]
        NFT["nftables inet c3_underlay<br/>VXLAN only from the other VTEP<br/>only VNI 1001-1003"]
        OVS["OVS ovs-iot (OpenFlow 1.3)<br/>fail-mode secure, stateful<br/>IoT: only ARP, ICMP, TCP 554"]
    end

    C5["C5 Monitoring<br/>link health R1/R2 + packet loss<br/>auto-fix: restore missing R1 route<br/>through C4, max 1 repair"]
    C6["C6 Security<br/>threat list (attacker, mistake, leak)<br/>pre-commit credential check"]

    INTENT --> CHECK
    YANG --> CHECK
    APPLY -- "C2 area: routes, bridges, VXLAN" --> NET
    APPLY -- "C3 area: one call of c3/way2-openflow/apply.sh" --> SEC
    SEC -. "enforced on the VTEPs" .-> NET
    NET -. "live state" .-> PLAN
    NET -. "live state" .-> DRIFT
    NET -. "measures" .-> C5
    C5 -- "repair request" --> PLAN
    C6 -. "protects" .-> REPO
```

## How the parts work together

| Part | Job | Owner | Key decision |
|---|---|---|---|
| C1 Intent with a schema | The desired network lives in one YAML file; our own YANG model and 7 semantic rules reject bad intent | DaoPhang | [ADR-001](adr/ADR-001-c1-schema-approach.md), [ADR-007](adr/ADR-007-c1-underlay-links-model.md) |
| C2 Underlay and tenants | Routed underlay with a backup path (R1 primary, R2 backup); one VXLAN overlay per tenant; startup and research share addresses | ChristineLeow04 | [ADR-002](adr/ADR-002-underlay-and-tenant-overlays.md) |
| C3 One job, two ways | Access control built with nftables (Way 1) and OpenFlow (Way 2), measured; Way 2 stateful chosen | huiminn7 | [ADR-003](adr/ADR-003-c3-access-control.md) |
| C4 Safe change pipeline | check → plan → apply → verify from committed intent; idempotent; drift detection | DaoPhang | [ADR-004](adr/ADR-004-c4-where-the-pipeline-runs.md), [ADR-008](adr/ADR-008-c4-who-writes-the-c3-area.md), [ADR-009](adr/ADR-009-c4-drift-is-report-only.md) |
| C5 Monitoring and one automatic fix | Two measurements (link health, packet loss); one bounded repair through C4 | angelim15 | [ADR-005](adr/ADR-005-c5-route-recovery.md) |
| C6 Security | Threat list with impact; credential check before every commit | angelim15 | [ADR-010](adr/ADR-010-c6-credential-check.md) |

## Rules that hold the design together

1. **One source of truth.** Every change starts as a commit to `c1/intent/teras-hub.yaml`. Nothing is changed by hand.
2. **Bad intent never reaches the network.** CHECK runs YANG and semantic rules before RENDER.
3. **One writer per area.** C4 writes the C2 area. C3's `apply.sh` is the only writer of the C3 area.
4. **Fail closed.** `ovs-iot` must stay `fail-mode secure` with no controller; VERIFY and DRIFT check this.
5. **Bounded automatic fixes.** C5 repairs at most once per run and stops if the plan contains any other change.

## Next work (aim: as complete as possible)

### 1. IPv6 dual-stack in every part

The brief gives two blocks: `10.62.0.0/16` and `fd00:NNNN::/32` (NNNN = last 4 digits of the lowest student ID).
Today the network is IPv4 only (C4 design Q31 put IPv6 out of scope; this reverses that). Plan, same shape as IPv4:

| Object | IPv4 (now) | IPv6 (planned) |
|---|---|---|
| VTEP loopbacks | `10.62.255.1/32`, `.2/32` | `fd00:NNNN:ff::1/128`, `::2/128` |
| Underlay links (4) | `10.62.0.0/30` … `.12/30` | `fd00:NNNN:0:1::/64` … `:4::/64` |
| startup and research (shared) | `10.62.10.11/.12` | `fd00:NNNN:10::11`, `::12` (same in both) |
| building-iot | `10.62.30.11/.12` | `fd00:NNNN:30::11`, `::12` |

| Part | Change |
|---|---|
| C1 | IPv6 types in YANG, check every address is inside `fd00:NNNN::/32`, IPv6 in the intent |
| C2 | IPv6 addresses and routes (R1 metric 100, R2 metric 200), IPv6 tests incl. tenant isolation |
| C3 | IoT allows ICMPv6 (neighbour discovery) and TCP 554 over IPv6 only; nft `ip6` rules; re-run tests and attacks over IPv6 |
| C4 | RENDER, PLAN, APPLY, VERIFY and DRIFT handle IPv6 addresses and routes |
| C5 | Packet loss measured over IPv4 and IPv6 |
| C6 | New threat: IPv6 bypass (traffic that avoids IPv4-only rules), with a test that proves it is blocked |

A new ADR records the decision (options: IPv4 only, tenants only, full dual-stack).

### 2. C4 API (M8), in the style of the Week 7 lab

A small REST API in `teras-c4` that runs the existing pipeline, so no change is made by hand:

| Method and path | Does |
|---|---|
| `POST /api/v1/auth/token` | Login; Bearer token; roles `netops` (write) and `viewer` (read only) |
| `GET /api/v1/plan` | Show what would change (dry run) |
| `POST /api/v1/apply` | Apply; `Idempotency-Key` so a repeated request runs once |
| `GET /api/v1/verify` | Run all tests |
| `GET /api/v1/drift` | Report hand changes |

- C5's automatic fix calls the API instead of the script.
- No password or token in Git (C6 check); credentials come from environment variables.
- Week 9 (NETCONF / RESTCONF) may change the transport; to confirm with the lecturer.

### 3. Merge order

PR #7 → PR #6 → `c1-c4` → PR #5 → this branch.

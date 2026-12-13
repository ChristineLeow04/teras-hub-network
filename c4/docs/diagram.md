# C1 + C4 diagram: intent -> pipeline -> network

Status: **v4, final** (2026-12-06), for DaoPhang's part of the design review's one-page diagram. Copied from
`../c4-design-draft/diagram.md` (verbatim in commit c1e5600). The diagram shows the design; what is built so far is
CHECK and RENDER ([../DESIGN.md](../DESIGN.md) §13).
Shows: the host wrapper `bash c4/pipeline.sh` (committed-intent guard), `c4/run.sh` in `teras-c4`, Option C (C4 writes
the C2 area, C3's script writes the C3 area), comparison-only flow and nft files, the refusal and `unexpected` paths, and
exit codes 0 / 1 / 2 / 3 (N6). Not rendered or syntax-checked (no Mermaid tool was run); paste into GitHub or
<https://mermaid.live> to check.

## Main diagram

```mermaid
flowchart LR
    subgraph REPO["Git repository: single source of truth"]
        INTENT["c1/intent/teras-hub.yaml<br/>intent"]
        YANG["c1/yang/teras-hub-intent.yang<br/>c1/semantic_check.py"]
    end

    HOST["Host: bash c4/pipeline.sh stage<br/>guard: COMMIT, INTENT_CLEAN<br/>(git runs here, not in the image)"]

    subgraph PIPE["sh c4/run.sh stage, inside teras-c4 (image teras-hub-runner:1)"]
        CHECK["1 CHECK<br/>validate.py: YANG<br/>semantic_check.py<br/>openflow only"]
        RENDER["2 RENDER, writes only c4/build/<br/>policy.env, apply.env, routes,<br/>desired-state.json<br/>compare-only: ovs-iot.flows, nft/*.json"]
        PLAN["3 PLAN<br/>read-only: ip, nft, ovs-vsctl, ovs-ofctl<br/>diff live vs c4/build/<br/>+ create, ~ update, - delete"]
        APPLY["4 APPLY, needs INTENT_CLEAN=yes<br/>re-runs CHECK, RENDER, PLAN<br/>apply: prints the plan, applies it<br/>apply --reviewed: must equal plan.json,<br/>then deletes plan.json"]
        C2W["C2 area, written by C4<br/>routes, addresses, bridges,<br/>VXLAN, ports, MTU, ip_forward"]
        C3W["C3 area, one call<br/>c3/way2-openflow/apply.sh<br/>replace-flows, nft flush + rewrite"]
        VERIFY["5 VERIFY<br/>test_policy 7/7, test_topology 30/30<br/>(IOT_BRIDGE_EXPECTED=ovs-iot), 4 links HEALTHY<br/>fail-mode secure, no controller, OVS up<br/>then PLAN last: 0 diffs, 0 unexpected"]
    end

    NET[("Live network in teras-c4<br/>10 namespaces, r1 primary 100, r2 backup 200<br/>VXLAN 1001, 1002, 1003<br/>nft c3_underlay, OVS ovs-iot secure")]

    REJECT["REJECTED<br/>exit 1, network untouched"]
    REFUSE["REFUSED by PLAN, exit 1<br/>needs rebuild /<br/>not supported by C3's apply.sh /<br/>policy change needs C3 diff<br/>(every reason printed)"]
    NOCHANGE["0 changes<br/>nothing written, exit 0"]
    UNEXP["UNEXPECTED objects<br/>e.g. badvni, rogue, extra ovs-iot port,<br/>extra chain in c3_underlay<br/>reported, never deleted<br/>APPLY still runs, exit 3"]

    INTENT --> HOST
    HOST --> CHECK
    YANG --> CHECK
    CHECK -- "bad intent" --> REJECT
    CHECK -- "valid" --> RENDER
    RENDER --> PLAN
    NET -. "live state" .-> PLAN
    PLAN -- "change it cannot apply" --> REFUSE
    PLAN -- "plan empty" --> NOCHANGE
    PLAN -- "changes: exit 3 for plan" --> APPLY
    PLAN -. "not owned by name" .-> UNEXP
    APPLY --> C2W
    APPLY -- "only if a C3-area change<br/>or vx-iot re-created" --> C3W
    C2W -- "writes" --> NET
    C3W -- "writes" --> NET
    APPLY --> VERIFY
    NET -. "tests" .-> VERIFY

    HAND["Hand change<br/>e.g. set-fail-mode standalone"] -. "not allowed" .-> NET
    DRIFT["DRIFT, report only<br/>= CHECK + RENDER + PLAN<br/>never writes, exit 3 on drift"]
    NET -. "live state" .-> DRIFT
```

What each brief requirement looks like in the diagram:

| Brief requirement | Where in the diagram |
|---|---|
| check -> plan -> apply -> verify | stages 1 to 5 |
| Bad intent rejected | CHECK -> REJECTED (no path from CHECK to the network) |
| Running twice changes nothing | second plain `apply`: PLAN -> "0 changes" |
| Hand changes detected | hand change -> network -> DRIFT |
| Rebuild from the repository | the rebuild diagram below |

Not drawn, to keep one page: which C3 call APPLY makes depends on `C3_POLICY_ENV_SUPPORTED` in `c4/constants.py`
(built at M3; `True` since C3 merged the diff on 2026-12-12); see [../DESIGN.md](../DESIGN.md) §6.3.

## Rebuild (optional second box)

```mermaid
flowchart LR
    CLONE["Fresh clone"] --> BOOT["Host: bash c4/bootstrap.sh"]
    BOOT --> IMG["docker build<br/>teras-hub-runner:1"]
    IMG --> RM["teras-c4 exists?<br/>remove only if labelled<br/>teras-hub.managed-by=c4-bootstrap"]
    RM --> RUN["docker run teras-c4<br/>privileged, network none<br/>repo read-only, c4/build writable"]
    RUN --> NETB["C2 setup_underlay.sh<br/>setup_overlays.sh<br/>C3 Way 2 STATEFUL=1"]
    NETB --> PIPEB["bash c4/pipeline.sh apply<br/>(plain apply, no saved plan)<br/>pipeline converges"]
    PIPEB --> OK["37 tests<br/>0 differences"]
    RM -- "no label" --> STOP["STOP<br/>container not touched"]
```

## Smaller version (if space is tight)

```mermaid
flowchart LR
    I["intent"] --> G["host guard<br/>pipeline.sh"]
    G --> C["CHECK"]
    C -- "bad" --> X["rejected, exit 1"]
    C -- "valid" --> R["RENDER<br/>c4/build/"]
    R --> P["PLAN"]
    P -- "cannot apply" --> F["refused, exit 1"]
    P -. "not owned" .-> U["unexpected<br/>reported, exit 3"]
    P -- "none" --> Z["0 changes, exit 0"]
    P -- "changes" --> A["APPLY<br/>C4: C2 area<br/>C3 script: C3 area"]
    A --> N[("network<br/>teras-c4")]
    A --> V["VERIFY<br/>tests, then PLAN"]
    N -. "read-only" .-> P
    N -. "drift, report only, exit 3" .-> D["DRIFT"]
```

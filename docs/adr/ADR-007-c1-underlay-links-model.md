# ADR-007: C1 Underlay Links Model — Model Links, Derive Routes

- Status: Accepted
- Date: 2026-12-05
- Component: C1 — Intent with a schema (extra record; used by C4's RENDER and the C5/C4 failover workflow)
- Author: DaoPhang

## Context

Until milestone M5 the intent described the underlay only as two paths: `r1` (primary, metric 100) and `r2`
(backup, metric 200). It held no links, interface names or next hops. That caused two problems:

- C4's RENDER could not produce C2's underlay routes from the intent. C2's routes are, for example,
  `ip -n vtep-a route replace 10.62.255.2/32 via 10.62.0.2 metric 100` (`c2/setup_underlay.sh`:65). C2 wants C4
  to become "the only automated writer" of route changes (`c2/INTEGRATION.md` §4), and failover is expected to
  become an intent change (plan, blocker 4).
- The rule "R1 and R2 are separate paths" could not be checked. It was recorded as "needs schema data" in ADR-001
  and in `c1/README.md`.

C2 builds four /30 links, each joining one VTEP to one router (`c2/setup_underlay.sh`:44-47, for example
`create_link vtep-a a-r1 10.62.0.1/30 r1 r1-a 10.62.0.2/30`). Each VTEP has one route per router to the other
VTEP's loopback, with that path's metric.

## Options considered

1. **Explicit routes per VTEP.** Each VTEP lists its routes: destination, next hop, metric.
   Pros: RENDER copies them almost line for line, and the intent reads like C2's script.
   Cons: every fact is stored twice. Each next hop has to match a link address that the intent does not hold, and
   each metric has to match its path. A failover means editing every VTEP's routes consistently. The paths cannot
   be checked for separateness, because the intent still has no links.
2. **Model the links and derive the routes.** Add a `router` list and a `link` list. Each link has two ends, and
   each end has a node, an interface, an address and a prefix length. A `path` names its router (a leafref). RENDER
   works out each route: on VTEP V, the route to the peer VTEP's loopback goes via the path router's address on
   the link {V, router}, with the path's metric.
   Pros: each fact is stored once. Failover is a change to one path's `role`/`metric`. `semantic_check.py` can check
   that the paths are separate (`[paths-separate]`), that both link ends share one network (`[link-same-subnet]`),
   that link addresses stay out of tenant networks (`[underlay-not-in-tenant]`), and that no interface name is used
   twice on a node (`[interface-unique]`).
   Cons: a larger schema, and RENDER has to do the derivation. The intent no longer shows the routes directly.
3. **Both: links and explicit routes.** The intent is complete and easy to read.
   Cons: two sources for the same route. They need a further check to agree, and either can drift from the other.

## Decision

**Option 2.** We chose it for three reasons:
- each fact is stored once: a link's addresses and interfaces appear in one place, and every route is derived from them;
- failover is a single change to one path's `role`/`metric`, with no per-VTEP route edits to keep consistent;
- it gives the data for `[paths-separate]`, `[link-same-subnet]` and the link part of `[underlay-not-in-tenant]`,
  which option 1 cannot check because it holds no links (option 3 can, but stores every route twice).

YANG revision 2026-12-06 adds `underlay/router`,
`underlay/link` (exactly two `end`s; `node` is a union of leafrefs to a VTEP or a router) and
`underlay/vxlan-dstport` (default 4789). `underlay/path/name` becomes a leafref to `underlay/router/name`.
`semantic_check.py` gains `[paths-separate]` and `[link-same-subnet]`, and `[underlay-not-in-tenant]` now also
covers link end addresses. The link values in `c1/intent/teras-hub.yaml` are copied from
`c2/setup_underlay.sh`:44-47. The link names (`vtep-a-r1`, ...) are chosen by C1, because C2 does not name links.

## Evidence

- `c1/tests/bad-link-unknown-node.yaml`, `bad-link-one-end.yaml` and `bad-path-unknown-router.yaml`: YANG rejects
  a link end on an unknown node, a link with one end, and a path through an unknown router. Each test fails for its
  own rule only, on libyang 2.1.148 and 3.12.2 (`c1/evidence/schema-tests.txt`).
- `c1/tests/semantic/bad-paths-shared.yaml`, `bad-link-different-subnets.yaml` and `bad-link-in-tenant.yaml`:
  the new semantic rules reject a backup path that crosses the primary router, link ends in two networks, and a
  link inside a tenant network (`c1/evidence/semantic-tests.txt`).
- `c1/evidence/schema-update.txt`: `pyang --check-update-from` reports the change of `path/name` from a string to
  a leafref as an intended tightening.
- Not yet evidence: RENDER does not exist yet (C4). Deriving C2's four routes (`c2/setup_underlay.sh`:65-69) from the intent will be shown by the
  C4 RENDER tests.

## Consequences

- Cost: RENDER must derive the routes and must be tested against C2's current routes. The schema is larger, and
  every link needs both ends written out.
- Failover (blocker 4, with C2 and C5) becomes a change to a path's role or metric, applied by the C4 pipeline.
- Known limit: `[paths-separate]` checks only direct VTEP–router links and direct links between two path routers.
  It does not catch r1 and r2 joined through a router with no path entry (r1–r3–r2). This is recorded in
  `c1/README.md`; DaoPhang decided against a graph search for now.
- We would change this decision if: C2's topology gains multi-hop paths or routes that cannot be derived from
  direct VTEP–router links; C5's failover needs different metrics per VTEP for the same path; routers that are not
  paths are added (then extend `[paths-separate]` to a graph search); or RENDER needs routes to other prefixes than
  the VTEP loopbacks.

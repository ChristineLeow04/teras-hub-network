# ADR-001: C1 Schema Approach — Our Own YANG Module, Checked with pyang and yanglint

- Status: Proposed (draft by Claude Code; awaiting DaoPhang's review)
- Date: 2026-12-05
- Component: C1 — Intent with a schema
- Author: DaoPhang

## Context

The brief asks for the network's desired state as files in the repository, plus a YANG model that
checks them, so "a wrong file is rejected before it reaches the network".
The intent has to hold things no standard model covers: the three tenants that must exist,
startup and research sharing `10.62.10.11/.12`, C3's VTEP peering and IoT allow list, and
`ovs-iot` staying in `fail-mode secure` (ADR-003). The C4 pipeline uses this model as its CHECK gate.
We also had to choose the tools that run the check, because `teras-c2` has no Python or YANG tools.

## Options considered

1. **Our own module (`teras-hub-intent`), importing only `ietf-inet-types`.** One small module shaped like
   our network. Each rule is a `must`, `unique`, `leafref` or `pattern`, and each `must` has its own
   `error-message`. Pros: covers all our rules, and is small enough to explain line by line.
   Cons: we maintain it; other tools don't know it.
2. **Reuse standard models** (IETF `ietf-interfaces`/`ietf-routing`/`ietf-access-control-list`, or OpenConfig).
   Pros: standard names. Cons: many large modules, and they still can't express "three tenants must exist",
   "shared addresses must stay" or "fail-mode must be secure" without our own augments.
3. **JSON Schema or Python checks only (Week 2 style).** Pros: simple. Cons: the brief requires YANG,
   and cross-field rules (leafref, `must`) are weaker.

## Decision

Option 1: our own module `c1/yang/teras-hub-intent.yang`, starting from the plan's Appendix A.
Tools: `pyang --strict -W error` checks the module (a warning counts as a failure), and
`yanglint` (libyang) checks intent data against it. Both run in the pipeline image `c4/runner/`
(Alpine 3.20: pyang 2.7.1, yanglint 2.1.148). Evidence comes from that image, because that is what the pipeline runs.
The course container (Week 8) uses libyang 3 (yanglint 3.12.2), which can word errors differently. So the schema
tests match **our own `error-message` text** (or the rule name/path), not libyang's wording, and pass on both versions.

## Evidence

- `c1/evidence/pyang-strict.txt`: the module passes `pyang --strict -W error` and compiles in yanglint 2.1.148,
  and also in 3.12.2 (reference run).
- `c1/evidence/yang-tree.txt`: tree diagram.
- `c1/evidence/tooling.txt`: exact tool versions in both containers.
- Rule-by-rule tests (one `bad-*.yaml` per rule) follow in milestone M3.

## Consequences

- Cost: we maintain the module and its revisions (`c1/yang/old/` + `pyang --check-update-from`).
  Every `must` needs an `error-message`, because the tests match on it. The group block (`10.62`) is
  hard-coded in a `pattern`. Rules YANG can't express (subnet arithmetic, symmetric peering) need a
  separate `semantic_check.py`. pyang comes from pip, because Alpine doesn't package it.
- We would change this decision if: the lecturer requires standard IETF/OpenConfig models; we adopt a
  NETCONF/RESTCONF server that needs them; or libyang 3 rejects something libyang 2 accepts.
  In that last case we would move the pipeline image to libyang 3.

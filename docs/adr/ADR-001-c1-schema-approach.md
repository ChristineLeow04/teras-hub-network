# ADR-001: C1 Schema Approach — Our Own YANG Module, Checked with libyang 2 in the Pipeline Image

- Status: Accepted
- Date: 2026-12-05
- Component: C1 — Intent with a schema
- Author: DaoPhang

## Context

The brief asks for the network's desired state as files in the repository, plus a YANG model that
checks them, so "a wrong file is rejected before it reaches the network". The intent has to hold things
no standard model covers: the three tenants that must exist, startup and research sharing
`10.62.10.11/.12`, C3's VTEP peering and IoT allow list, and `ovs-iot` staying in `fail-mode secure`
(ADR-003). The C4 pipeline uses this model as its CHECK gate. Two things had to be decided:
**how to model the intent**, and **where the YANG tools run** (`teras-c2` has no Python or YANG tools).

## Options considered

### How to model the intent

1. **Our own module (`teras-hub-intent`), importing only `ietf-inet-types`.** One small module shaped like our
   network. Each rule is a `must`, `unique`, `leafref` or `pattern`, and each `must` has its own `error-message`.
   Pros: covers all our rules, and is small enough to explain line by line. Cons: we maintain it; other tools don't know it.
2. **Reuse standard models** (IETF `ietf-interfaces`/`ietf-routing`/`ietf-access-control-list`, or OpenConfig).
   Pros: standard names. Cons: many large modules, and they still can't express "three tenants must exist",
   "shared addresses must stay" or "fail-mode must be secure" without our own augments.
3. **JSON Schema or Python checks only (Week 2 style).** Ruled out by the brief, which requires a YANG model.

### Where the YANG tools run

A. **The pipeline image `c4/runner/` (alpine:3.20) with libyang 2 (yanglint 2.1.148) and pyang 2.7.1.**
   Pros: one image for the whole pipeline. `teras-c2` is created from it, so CHECK, PLAN, APPLY and VERIFY all
   run in the same place, and the evidence comes from the tools that actually run. No Docker socket is mounted,
   and nothing is downloaded at demo time. C2 and C3's scripts were built and tested on Alpine
   (`c3/tests/test_policy.sh` calls `busybox nc`).
   Cons: libyang 2 is older than the course's libyang 3, and its error wording differs. Alpine 3.20, 3.21 and
   3.22 all package only libyang 2.1.148, so moving to libyang 3 would mean building it from source or
   changing the base image. pyang has to come from pip.
B. **A separate runner with libyang 3 (yanglint 3.12.2), as in the course's Week 8 container** (`python:3.12`,
   Debian 13, `libyang3-tools`).
   Pros: the same tools as the course lab; a newer libyang.
   Cons: a second image to keep in step. To reach the network in `teras-c2`, it would need either the Docker
   socket mounted (anyone who controls the socket controls the host, which is a C6 risk we ruled out) or
   `teras-c2` moved to Debian, where C2 and C3's scripts have never been tested.

## Decision

**Option 1 with option A.** Our own module `c1/yang/teras-hub-intent.yang` (from the plan's Appendix A) is checked by
`pyang --strict -W error` (a warning counts as a failure). `yanglint` checks the intent data against it, inside
the pipeline image. We picked libyang 2 because it is what the pipeline actually runs, in the one image that also
holds the network, with no Docker socket. Because libyang 2 and 3 word errors differently, the schema tests match
**our own `error-message` text** (or the rule name/path), not libyang's wording. We also run every test on
libyang 3 as a reference. Those runs found one real difference, not only in wording: libyang 3.12.2 did not apply
our `10.62` pattern to a type derived from `inet:ipv4-address-no-zone`, so it accepted addresses outside the group
block, while libyang 2.1.148 rejected them. We now base `group-ipv4` on `inet:ipv4-address` with the same pattern,
and both versions reject them.

## Evidence

- `c1/evidence/pyang-strict.txt`: the module passes `pyang --strict -W error` and compiles in yanglint 2.1.148
  and 3.12.2.
- `c1/evidence/validate-good.txt`: the intent is VALID on 2.1.148 (no network) and 3.12.2.
- `c1/evidence/tooling.txt` and `c1/evidence/libyang-versions.txt`: exact versions, and that Alpine 3.20–3.22
  only package libyang 2.1.148 while Debian 13 has 3.12.2.
- `c1/evidence/schema-update.txt`: `pyang --check-update-from` from revision 2026-12-05 to 2026-12-06 (M5).
- `c1/evidence/schema-tests.txt`: one `bad-*.yaml` per rule, each rejected for its own rule, on libyang 2.1.148
  and 3.12.2. With the original typedef, libyang 3 accepted `bad-address-outside-block.yaml` (10.63.10.11) and
  libyang 2 rejected it. This supports option A: libyang versions can differ in what they *enforce*, so the
  evidence must come from the version the pipeline actually runs, with libyang 3 kept as a cross-check.

## Consequences

- Cost: we maintain the module and its revisions (`c1/yang/old/` + `pyang --check-update-from`). Every `must` needs
  an `error-message`, because the tests match on it. The group block (`10.62`) is hard-coded in a `pattern`.
  Rules YANG can't express (subnet arithmetic, symmetric peering) need a separate `semantic_check.py`.
  "R1 and R2 are separate paths" needed schema data the intent did not hold (links or next hops); M5 added the
  links, and `semantic_check.py` now checks it as `[paths-separate]`. We stay one major libyang version behind the course.
- Revisions: "released" means merged to `main` (pushing the `c1-c4` branch does not count). Until the merge, a schema
  change edits the current unreleased revision in place and updates its description. A new revision is optional, for
  when we want `schema-update` evidence: M5 made one (revision 2026-12-06), with the previous module in `c1/yang/old/`
  and `pyang --check-update-from` saved to `c1/evidence/schema-update.txt`. M5 tightens rules on purpose (new
  `must`s, mandatory leaves and a `unique`), which that check reports as errors; this is acceptable only because the
  module has not been released. From the merge to `main` onwards, every schema change gets a new dated revision and a
  heads-up to the group, because a change (above all a tightening) can reject intent files that teammates and C4
  already rely on (see `c1/README.md`, "Schema revisions"). The check does not catch every tightening (it missed a 32
  to 15 character limit), so each revision's diff is also reviewed by hand.
- We would change this decision if: the lecturer requires standard IETF/OpenConfig models; we adopt a
  NETCONF/RESTCONF server that needs them; libyang 2 and 3 disagree about an intent in either direction (one accepts
  what the other rejects; the reference runs would show it) and the module cannot be written to work the same on both;
  or Alpine starts packaging libyang 3. In the last two cases we would move the image to libyang 3.

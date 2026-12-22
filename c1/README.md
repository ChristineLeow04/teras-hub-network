# Teras Hub — C1 Intent with a schema

Owner: DaoPhang. Plan: [docs/plan/C1-C4-Task-Breakdown.md](../docs/plan/C1-C4-Task-Breakdown.md) (section 4).

C1 holds the network's desired state (the intent) and the YANG model that checks it.
A wrong intent file is rejected before it reaches the network. The C4 pipeline reads
the intent and the YANG module from this folder; it never keeps its own copy.

## Layout

| Path | What | Status |
|---|---|---|
| `yang/teras-hub-intent.yang` | YANG module | M1 done; M5: revision 2026-12-06; M9a: revision 2026-12-12 (host IPv6) |
| `yang/old/` | previous revisions (`<module>@<date>.yang`), for `pyang --check-update-from` | `teras-hub-intent@2026-12-05.yang`, `teras-hub-intent@2026-12-06.yang` (M9a) |
| `lint_yang.sh` | checks the module: `pyang --strict -W error` + `yanglint` | M1 done |
| `tooling.sh` | prints tool versions | M0 done |
| `intent/teras-hub.yaml` | the intent (single source of truth); values from `c2/setup_underlay.sh`, `c2/setup_overlays.sh`, `c3/policy.env` | M2 done; M5: links, routers, names; M9a: startup and research host IPv6; ADR-011 stage 2: building-iot host IPv6 |
| `validate.py` | CHECK gate: YAML -> YANG JSON -> `yanglint` | M2 done |
| `semantic_check.py` | rules YANG cannot express (runs after `validate.py`) | M4 done; M5: 7 rules; M9a: `[host-subnet]` for IPv6, `[ipv6-in-block]` |
| `tests/` | `good.yaml` (copy of the intent), `good-*.yaml` (other valid forms, 3), one `bad-*.yaml` per rule (35), `run_tests.sh` | M3 done; M5; M9a |
| `tests/semantic/` | `bad-*.yaml` per semantic rule case (12), `test_ipv6_in_block.py`, `run_semantic_tests.sh` | M4 done; M5; M9a |
| `make_evidence.sh` | regenerates every file in `evidence/`, printing the exact commands | done |
| `proposals/` | drafts DaoPhang sends to other owners (C5/C6 intent fields) | draft, not yet sent |
| `evidence/` | real output only | per milestone |

## How to run

All commands run in Docker, from the repo root, in the pipeline image built from `c4/runner/`.
Use PowerShell or any shell; quote the path, because it contains spaces.

```sh
docker build --provenance=false -t teras-hub-runner:1 c4/runner
docker run --rm -v "${PWD}:/workspace:ro" -w /workspace teras-hub-runner:1 sh c1/tooling.sh     # M0
docker run --rm -v "${PWD}:/workspace:ro" -w /workspace teras-hub-runner:1 sh c1/lint_yang.sh   # M1
docker run --rm -v "${PWD}:/workspace:ro" -w /workspace teras-hub-runner:1 pyang -f tree c1/yang/teras-hub-intent.yang
docker run --rm --network none -v "${PWD}:/workspace:ro" -w /workspace teras-hub-runner:1 python3 c1/validate.py   # M2
docker run --rm --network none -v "${PWD}:/workspace:ro" -w /workspace teras-hub-runner:1 sh c1/tests/run_tests.sh   # M3
docker run --rm --network none -v "${PWD}:/workspace:ro" -w /workspace teras-hub-runner:1 python3 c1/semantic_check.py   # M4
docker run --rm --network none -v "${PWD}:/workspace:ro" -w /workspace teras-hub-runner:1 sh c1/tests/semantic/run_semantic_tests.sh   # M4 tests
```

`lint_yang.sh` exits 0 only if both checks pass. A pyang warning counts as a failure.

`validate.py [INTENT] [--emit-json PATH]` checks an intent file (default `c1/intent/teras-hub.yaml`).
It needs no network and no credentials. C4 imports `validate()` and calls it before touching the network.
`--emit-json` writes the JSON given to yanglint, even when the YANG check fails. Otherwise nothing is written.

| Exit code | Meaning | Examples |
|---|---|---|
| 0 | valid intent | `VALID: c1/intent/teras-hub.yaml` |
| 1 | invalid intent: stop | broken YAML, a **duplicate key** (named with its line), a value JSON cannot hold (e.g. an unquoted date), any YANG rule failing |
| 2 | the check could not run: stop | intent file missing, `yanglint` not installed, bad arguments |

Anything other than 0 means the pipeline must not go on.

`tests/run_tests.sh` runs `validate.py` on the intent, `good.yaml` and each `good-*.yaml` (must exit 0) and on every `tests/bad-*.yaml`
(must exit 1). Each bad file changes `good.yaml` in one way and lists `# expect:` lines; the test passes only if
the output contains every one (whitespace squeezed). The expect text is our YANG `error-message` where the rule has
one, otherwise the data path plus the rule word, which is the same in libyang 2 and 3. Each bad file also has
`# errors: N`: the output must contain exactly N lines starting with `libyang err` (equal on libyang 2 and 3), so a
file that breaks a second rule fails the test. Four files expect 2 (`bad-address-outside-block`, `bad-name-too-long`,
`bad-api-secret-in-intent`, `bad-api-token-lifetime-too-long`): libyang drops the invalid value and then also reports
it as missing (`Mandatory node "address"...`, `List instance is missing its key "name"`, `Mandatory node
"secret-env"...`, or our own "token-lifetime is required" `must`). That follow-on line points at the same broken
value, not a second rule, and is accepted. `bad-duplicate-key` expects 0, because `validate.py` rejects it before
yanglint runs.

`semantic_check.py [INTENT]` checks rules YANG cannot easily express. It reads YAML like `validate.py` (duplicate keys
rejected) and uses the same exit codes. C4 imports `semantic_check(data)` (a list of messages; empty = OK). Each
message starts with a rule id. `tests/semantic/run_semantic_tests.sh` checks that each bad file is YANG-valid and is
rejected by its own rule id only. `[ipv6-in-block]` cannot be reached by a YANG-valid file (YANG's pattern rejects it
first), so `tests/semantic/test_ipv6_in_block.py` tests it on data.

### Rules YANG cannot easily express

| Rule id | Rule | Why not YANG | Status |
|---|---|---|---|
| `[host-subnet]` | all hosts of a tenant are in one network (`address/prefix-length`); no host on the network or broadcast address. M9a: the same for `ipv6-address/ipv6-prefix-length`; no host on the subnet-router anycast address (RFC 4291 2.6.1) | prefix arithmetic; XPath 1.0 has no IP maths | done (network/broadcast part only for prefix length <= 30, anycast part only for IPv6 prefix length <= 126, see below) |
| `[underlay-not-in-tenant]` | no VTEP address and no link end address is inside any tenant host's network | prefix arithmetic | done (link ends added in M5) |
| `[peering-symmetric]` | if VTEP A accepts VXLAN from B, B accepts from A | a check across two list entries; with two VTEPs YANG already forces it, so the test adds a third VTEP | done |
| `[tenant-vni-allowed]` | every tenant VNI is in `access-policy/allowed-vni` | the leafref only checks the other direction | done |
| `[paths-separate]` | R1 and R2 are separate paths: each path's router has a direct link to every VTEP, and no link joins two path routers | a graph check over links | M5 (does not see a join through a router that is not a path, e.g. r1-r3-r2) |
| `[link-same-subnet]` | both ends of a link are in one network (same network address and prefix length) | prefix arithmetic | M5 |
| `[ipv6-in-block]` | every host `ipv6-address` is inside `fd00:4962::/32` (and has no zone) | YANG checks it too, with a pattern; this checks it again with Python's `ipaddress`, which reads every text form, in case a libyang version skips the pattern (the `group-ipv4` finding below) | M9a |
| `[interface-unique]` | no interface name is used twice on the same node (link ends, tenant bridges and VXLAN interfaces, VTEP ports, OVS bridges, host interfaces) | names come from several lists and depend on which VTEP hosts each tenant | M5 |

`[host-subnet]` and prefix lengths 31 and 32 (decided by DaoPhang): there is no network/broadcast check for them.
A /31 is a valid point-to-point network (RFC 3021): both addresses are usable hosts. A /32 needs no such check,
because two /32 hosts in one tenant are always in two different networks, so the one-network part of the rule already
rejects them. `bad-underlay-in-tenant.yaml` changes both startup hosts' prefix length: that is one logical change
(the startup network), because changing only one host would also break `[host-subnet]`.

**Fixed finding:** libyang 3.12.2 did not apply our `pattern` to `group-ipv4` while it was derived from
`inet:ipv4-address-no-zone`, so it accepted addresses outside `10.62.0.0/16` (libyang 2.1.148 rejected them).
`group-ipv4` is now based on `inet:ipv4-address`; both versions reject them. See ADR-001.

## Where the values come from

Every value in the intent comes from C2's or C3's files (`c2/setup_underlay.sh`, `c2/setup_overlays.sh`,
`c3/policy.env`, `c3/way2-openflow/apply.sh`), except these, which are **chosen by C1, not from C2/C3**:

| Value | Where | Why |
|---|---|---|
| link names `vtep-a-r1`, `vtep-b-r1`, `vtep-a-r2`, `vtep-b-r2` | `intent/teras-hub.yaml` | C2 does not name its links; each name is the VTEP plus the router |
| `mtu` range 68..65535 | YANG, tenant `mtu` | 68 is the IPv4 minimum MTU; 65535 is the uint16 maximum |
| link `prefix-length` range 8..31 | YANG, link `end` | /31 is a valid point-to-point network (RFC 3021), as decided for hosts |
| `vxlan-dstport` range 1..65535 | YANG, underlay | the same range as the existing `port` leaf |
| host IPv6 addresses `fd00:4962:10::11`/`::12` (startup and research), `fd00:4962:30::11`/`::12` (building-iot, ADR-011 stage 2) | `intent/teras-hub.yaml` | the group's IPv6 plan (CLAUDE.md "IPv6 dual-stack", `docs/design.md` section 11); the same addresses as `c2/setup_overlays.sh` (building-iot since d042101); C3's policy allows IoT ICMPv6 and TCP 554 (4bd04e9) |
| `ipv6-prefix-length` range 8..128, default 64 | YANG, host | mirrors the IPv4 host range (8..32); /64 is the group plan's tenant prefix |
| mtu at least 1280 for a tenant with IPv6 | YANG, `must` on host `ipv6-address` | 1280 is the IPv6 minimum link MTU (RFC 8200 section 5) |
| `api/token-lifetime` 900 s, range 60..3600 s | intent; YANG `api` | curveball (leaked API token, ADR-012): DaoPhang chose 15 minutes and the range 60..3600 s, a one-hour maximum (2026-12-18) |
| `api/client` `viewer` and `netops`, secrets in `TERAS_API_VIEWER_SECRET` and `TERAS_API_NETOPS_SECRET` | intent | the roles planned for the C4 API in `docs/design.md` section 11; the variable names are C4's (values in `c4/.env`, never in Git) |
| token ID: 12 lower-case hex characters | YANG typedef `token-id` | the form C4's API prints in its audit log |

## Schema revisions

"Released" means merged to `main` (see below). **Until the merge**, a schema change edits the current unreleased
revision in place and updates its description (YANG allows only one revision per date). A new revision is optional,
for when we want `schema-update` evidence: then the previous module is copied to `yang/old/` first, and
`bash c1/make_evidence.sh schema-update` saves the output of `pyang --check-update-from` to
`evidence/schema-update.txt`. M5 did this: revision 2026-12-06, with the previous module in
`yang/old/teras-hub-intent@2026-12-05.yang`.

`--check-update-from` reports every change that is not backward compatible (RFC 7950 section 11) as an error: a new
`must`, a new mandatory leaf, a new `unique`, a changed base type. Revision 2026-12-06 (M5) makes such changes on
purpose, so that check exits 1 and each error is explained in the M5 report. This was acceptable then because the
module had not been released. "Released" means merged to `main`: teammates work from `main`, so pushing the
`c1-c4` branch did not count. The module was released on 2026-12-21 (PR #10), at revision 2026-12-12. Where C2 gives a
natural value, a new leaf has a default instead of `mandatory` (`mtu` 1450, `vxlan-dstport` 4789), so older intent
files are not broken by it.

**After the merge to `main`**, teammates' intent files and C4's pipeline depend on the module, so every schema change
gets a new dated revision (old module in `yang/old/`), the `--check-update-from` evidence, and a heads-up to the group
(who is affected and what to change) before it is merged. This matters most for a change that tightens a rule: it
can reject an intent that was valid yesterday.

**M9a (revision 2026-12-12, host IPv6):** DaoPhang chose a new dated revision with the previous module copied to
`yang/old/teras-hub-intent@2026-12-06.yang`. Every new rule is a `must` on the new optional `ipv6-address` leaf
(all hosts of a tenant or none, unique in a tenant, research and startup share their IPv6 addresses, mtu >= 1280),
never a new `must` or `unique` on an existing node, so `--check-update-from` exits 0: an intent valid under
2026-12-06 is still valid. The shared-address rule compares libyang's canonical values: `good-ipv6-text-forms.yaml`
(startup in upper case and unshortened, research in short lower case) is accepted on libyang 2.1.148.
`bad-ipv6-outside-block` expects 8 error lines: 4 pattern errors, and for each dropped address the follow-on
`When condition "../ipv6-address" not satisfied` of the same host's `ipv6-prefix-length`.

**Curveball (leaked API token, ADR-012), added to revision 2026-12-12 in place on 2026-12-18:** the module is
still unreleased (not on `main`), so the new optional container `api` went into the current revision, with its
description updated. Its rules are all inside `api`: `token-lifetime` 60..3600 seconds (a token must expire within one
hour), `token-lifetime` required when there is a client, `secret-env` must look like an environment variable name,
no two clients share one (`unique`), and revoked token IDs have the audit log's form. An intent without `api` is still
valid (the API then accepts no login). The new schema tests are `tests/bad-api-*.yaml`.

`--check-update-from` does not catch everything: it did not report that the OVS bridge `name` went from `short-name`
(1 to 32 characters) to `if-name` (1 to 15), because both are strings. Review the diff of each revision by hand too.

## Evidence

All evidence files are written by `bash c1/make_evidence.sh` (Git Bash or any bash with Docker). Every `$ ` line is the
exact command that ran, followed by its output and exit code. Each file also records the date, commit, uncommitted
`c1` files and the image ID.

| File | Shows |
|---|---|
| `evidence/tooling.txt` | tool versions: pipeline image (libyang 2.1.148) and course container (libyang 3.12.2) |
| `evidence/pyang-strict.txt` | the module passes `pyang --strict -W error` and compiles in `yanglint` (both libyang versions) |
| `evidence/yang-tree.txt` | `pyang -f tree` diagram for the report |
| `evidence/validate-good.txt` | the intent is VALID with no network (libyang 2 and 3), and the JSON yanglint checks |
| `evidence/schema-tests.txt` | schema tests on libyang 2.1.148 and 3.12.2: each bad file rejected for its own rule, with the expected error count |
| `evidence/semantic-tests.txt` | semantic tests on libyang 2 and 3: each bad file is YANG-valid and fails only its own rule |
| `evidence/schema-update.txt` | `pyang --check-update-from` against the previous revision in `yang/old/` (see "Schema revisions") |
| `evidence/libyang-versions.txt` | Alpine 3.20–3.22 package only libyang 2.1.148; Debian 13 has 3.12.2 (for ADR-001) |

## Decisions

- [ADR-001: C1 schema approach](../docs/adr/ADR-001-c1-schema-approach.md)
- [ADR-007: C1 underlay links model](../docs/adr/ADR-007-c1-underlay-links-model.md)
- [ADR-012: curveball, leaked API token](../docs/adr/ADR-012-curveball-leaked-api-token.md) (the `api` container)

## AI use

Claude Code (Anthropic) set up this folder, under the rules in `CLAUDE.md`. It wrote `tooling.sh`,
`lint_yang.sh`, `validate.py` and `make_evidence.sh`, and copied the YANG module and the intent from the starters in the plan (Appendices A and B, which were also
written with AI help). It ran the checks and saved their output to `evidence/`, and it drafted ADR-001. Two Claude Code
subagents wrote the M3 tests (`tests/good.yaml`, the 17 `tests/bad-*.yaml`, `tests/run_tests.sh`) and M4
(`semantic_check.py`, `tests/semantic/`), ran them on libyang 2 and 3, and saved `evidence/schema-tests.txt` and
`evidence/semantic-tests.txt`.
For M5, Claude Code wrote revision 2026-12-06 of the YANG module, the new intent and `good.yaml`, and
`proposals/c5-c6-intent-fields.md`. Two subagents rebuilt and extended the schema tests (`tests/bad-*.yaml`) and the
semantic rules and tests (`semantic_check.py`, `tests/semantic/`).
For M9a (IPv6 for tenant hosts), Claude Code wrote revision 2026-12-12 of the YANG module, the IPv6 parts of
`semantic_check.py`, the intent and `good.yaml` changes, the new `tests/good-*.yaml`, `tests/bad-ipv6-*.yaml`,
`tests/semantic/bad-ipv6-*.yaml` and `tests/semantic/test_ipv6_in_block.py`, and ran the tests in the pipeline image.
For the curveball (leaked API token, ADR-012), Claude Code wrote the `api` container and `token-id` typedef in revision
2026-12-12, the intent's `api` section and `good.yaml`, and the five `tests/bad-api-*.yaml`, and ran the C1 tests in
the pipeline image; DaoPhang chose the values (token lifetime, range, where the settings live).
DaoPhang reviews every file and must be able to explain each line.

# Teras Hub — C1 Intent with a schema

Owner: DaoPhang. Plan: [docs/plan/C1-C4-Task-Breakdown.md](../docs/plan/C1-C4-Task-Breakdown.md) (section 4).

C1 holds the network's desired state (the intent) and the YANG model that checks it.
A wrong intent file is rejected before it reaches the network. The C4 pipeline reads
the intent and the YANG module from this folder; it never keeps its own copy.

## Layout

| Path | What | Status |
|---|---|---|
| `yang/teras-hub-intent.yang` | YANG module | M1 done |
| `yang/old/` | previous revisions, for `pyang --check-update-from` | from the first schema change |
| `lint_yang.sh` | checks the module: `pyang --strict -W error` + `yanglint` | M1 done |
| `tooling.sh` | prints tool versions | M0 done |
| `intent/teras-hub.yaml` | the intent (single source of truth) | M2 done |
| `validate.py` | CHECK gate: YAML -> YANG JSON -> `yanglint` | M2 done |
| `semantic_check.py` | rules YANG cannot express (runs after `validate.py`) | M4: 2 of 5 rules (3 open) |
| `tests/` | `good.yaml` (copy of the intent), one `bad-*.yaml` per rule (17), `run_tests.sh` | M3 done (1 open finding) |
| `tests/semantic/` | one `bad-*.yaml` per semantic rule, `run_semantic_tests.sh` | M4 |
| `evidence/` | real output only | per milestone |

## How to run

All commands run in Docker, from the repo root, in the pipeline image built from `c4/runner/`.
Use PowerShell or any shell; quote the path, because it contains spaces.

```sh
docker build -t teras-hub-runner:1 c4/runner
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

`tests/run_tests.sh` runs `validate.py` on the intent and `good.yaml` (must exit 0) and on every `tests/bad-*.yaml`
(must exit 1). Each bad file changes `good.yaml` in one way and lists `# expect:` lines; the test passes only if
the output contains every one (whitespace squeezed). The expect text is our YANG `error-message` where the rule has
one, otherwise the data path plus the rule word, which is the same in libyang 2 and 3.

`semantic_check.py [INTENT]` checks rules YANG cannot easily express. It reads YAML like `validate.py` (duplicate keys
rejected) and uses the same exit codes. C4 imports `semantic_check(data)` (a list of messages; empty = OK). Each
message starts with a rule id, e.g. `[peering-symmetric]`. Implemented: `[peering-symmetric]`, `[tenant-vni-allowed]`.
Open: host subnet, underlay-vs-tenant subnet, separate R1/R2 paths (questions to DaoPhang).

**Known finding (open):** libyang 3.12.2 (course container) does not apply our `pattern` on `group-ipv4` (derived from
`inet:ipv4-address-no-zone`), so it accepts addresses outside `10.62.0.0/16`. libyang 2.1.148 (pipeline image) rejects them.

## Evidence

| File | Shows |
|---|---|
| `evidence/tooling.txt` | tool versions: pipeline image (libyang 2.1.148) and course container (libyang 3.12.2) |
| `evidence/pyang-strict.txt` | the module passes `pyang --strict -W error` and compiles in `yanglint` (both libyang versions) |
| `evidence/yang-tree.txt` | `pyang -f tree` diagram for the report |
| `evidence/validate-good.txt` | the intent is VALID with no network (libyang 2 and 3), and the JSON yanglint checks |
| `evidence/schema-tests.txt` | schema tests: PASS 19 / FAIL 0 on libyang 2.1.148; on 3.12.2 `bad-address-outside-block.yaml` is accepted (finding above) |
| `evidence/semantic-tests.txt` | semantic tests: PASS 3 / FAIL 0 on libyang 2 and 3; each bad file is YANG-valid and fails only its own rule |
| `evidence/libyang-versions.txt` | Alpine 3.20–3.22 package only libyang 2.1.148; Debian 13 has 3.12.2 (for ADR-001) |

## Decisions

- [ADR-001: C1 schema approach](../docs/adr/ADR-001-c1-schema-approach.md)

## AI use

Claude Code (Anthropic) set up this folder, under the rules in `CLAUDE.md`. It wrote `tooling.sh`,
`lint_yang.sh` and `validate.py`, and copied the YANG module and the intent from the starters in the plan (Appendices A and B, which were also
written with AI help). It ran the checks and saved their output to `evidence/`, and it drafted ADR-001. Two Claude Code
subagents wrote the M3 tests (`tests/good.yaml`, the 17 `tests/bad-*.yaml`, `tests/run_tests.sh`) and M4
(`semantic_check.py`, `tests/semantic/`), ran them on libyang 2 and 3, and saved `evidence/schema-tests.txt` and
`evidence/semantic-tests.txt`.
DaoPhang reviews every file and must be able to explain each line.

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
| `semantic_check.py` | rules YANG cannot express | M4 |
| `tests/` | `good.yaml`, `bad-*.yaml`, `run_tests.sh` | M3 |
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

## Evidence

| File | Shows |
|---|---|
| `evidence/tooling.txt` | tool versions: pipeline image (libyang 2.1.148) and course container (libyang 3.12.2) |
| `evidence/pyang-strict.txt` | the module passes `pyang --strict -W error` and compiles in `yanglint` (both libyang versions) |
| `evidence/yang-tree.txt` | `pyang -f tree` diagram for the report |
| `evidence/validate-good.txt` | the intent is VALID with no network (libyang 2 and 3), and the JSON yanglint checks |
| `evidence/libyang-versions.txt` | Alpine 3.20–3.22 package only libyang 2.1.148; Debian 13 has 3.12.2 (for ADR-001) |

## Decisions

- [ADR-001: C1 schema approach](../docs/adr/ADR-001-c1-schema-approach.md)

## AI use

Claude Code (Anthropic) set up this folder, under the rules in `CLAUDE.md`. It wrote `tooling.sh`,
`lint_yang.sh` and `validate.py`, and copied the YANG module and the intent from the starters in the plan (Appendices A and B, which were also
written with AI help). It ran the checks and saved their output to `evidence/`, and it drafted ADR-001.
DaoPhang reviews every file and must be able to explain each line.

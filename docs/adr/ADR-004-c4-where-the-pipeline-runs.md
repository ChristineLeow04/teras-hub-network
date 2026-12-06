# ADR-004: C4 — Where the Pipeline Runs and How It Is Started

- Status: Accepted
- Date: 2026-12-06
- Component: C4 — A safe change pipeline
- Author: DaoPhang
- Review again: at M8 (the committed-intent guard, see Consequences)

## Context

The pipeline has to run the same way on every member's machine. The group works on Windows with Docker Desktop.
There is no `make` on the host, and WSL must not be relied on. The network is a set of Linux network namespaces inside
one privileged container. CHECK needs `yanglint` and `pyang`, which the C2/C3 container (`teras-c2`, plain
`alpine:3.20` plus `apk add`) does not have. The plan also wants every run tied to a Git commit ("only committed
intent reaches the network"), but the image has no `git`, and the repo is a Windows bind mount. Teammates keep using
`teras-c2` for C2 and C3 work, so the pipeline must not take over or delete their container. Mounting the Docker
socket into a container was ruled out earlier (CLAUDE.md, "Pipeline image (decided)").

Four questions: **where each stage runs**, **what the entry point is**, **where the committed-intent guard runs**, and
**which container the pipeline uses**.

## Options considered

### Where the stages run

| Option | For | Against |
|---|---|---|
| **A. One pipeline image (`c4/runner/Dockerfile`) for everything.** CHECK and RENDER run in a throwaway container (`--network none`). Stages that need the network run in a long-lived network container made from the same image, through `docker exec`. | One set of pinned tools. CHECK provably cannot reach the network. Nothing is installed at demo time. | The host needs Docker and a bash shell. |
| B. A separate runner container that drives the network container through the Docker socket | One place for all pipeline code | The Docker socket gives root on the host; already ruled out |
| C. Run everything inside teammates' `teras-c2` | No new container | Their container has no YANG tools. Our runs and their manual work would disturb each other ("do not run cleanup while someone else is using the topology"). |

### Entry point

| Option | For | Against |
|---|---|---|
| **A. `c4/run.sh <stage>` inside the container, started by the host wrapper `c4/pipeline.sh` (Git Bash)** | Works on the Windows host as it is. One POSIX `sh` script inside. | Two scripts (host bash, container sh) |
| B. A Makefile (plan section 5.11) | Familiar `make check`, `make apply` | No `make` on the Windows host. It would still need a Docker wrapper, and `make` added to the image. |

### Committed-intent guard

| Option | For | Against |
|---|---|---|
| **A. The host wrapper runs `git` and passes `COMMIT` and `INTENT_CLEAN` into the container** | `git` is already on the host (Git Bash). No new package in the image. No bind-mount ownership problems. | The container trusts what the host passes in |
| B. Add `git` to the image and run the check inside | The check sits next to the stage that uses it | One more package to pin. On a Windows bind mount, `git` refuses the repo ("dubious ownership") unless `safe.directory` is set. |

### Container name

| Option | For | Against |
|---|---|---|
| **A. `teras-c4` by default (`CONTAINER=` to override). `c4/bootstrap.sh` labels the containers it creates (`teras-hub.managed-by=c4-bootstrap`) and only ever removes a container that carries that label.** | It cannot clash with or delete a teammate's container | Two copies of the network can exist on one machine (`teras-c2` and `teras-c4`) |
| B. Use the name `teras-c2` | One container | Collides with the name C2 and C3 document for their own work: `c2/README.md` (lines 35, 43, 46, 140-141), `c3/README.md` (25, 35-36), and the comment in `c3/tests/test_policy.sh` (line 4). No script in `c2/` or `c3/` uses the name. |

## Decision

DaoPhang's answers of 2026-12-06 (questions Q1, Q2 and Q5), and the exit codes DaoPhang set the same day:

- **Where:** option A, one pipeline image. CHECK and RENDER run in `docker run --rm --pull never --network none`.
  The repo is mounted read-only, and only `c4/build/` is writable. So no stage can write into `c2/` or `c3/`: the
  mount refuses it. The network container is mounted the same way, also with `--network none`.
- **Entry point:** option A. `bash c4/pipeline.sh check|render` on the host, `sh c4/run.sh <stage>` inside. No Makefile.
- **Guard:** option A. `c4/pipeline.sh` sets `COMMIT` (`git rev-parse --short HEAD`) and `INTENT_CLEAN` (`yes` only if
  `git status --porcelain -- c1/intent c1/yang "$INTENT"` is empty). `c4/run.sh` prints both on every run, and prints
  `MISSING` when a stage was started without the wrapper. CHECK and RENDER only report them. APPLY (a later
  milestone) must refuse when either is missing or `INTENT_CLEAN` is not `yes`. M4 update (2026-12-06): built in
  `c4/apply.py` (`guard()`), run by `c4/run.sh` before CHECK; it also refuses any `INTENT` other than the default
  intent, and prints every reason (`c4/evidence/pipeline-apply.txt`). M6 update (2026-12-06): DRIFT uses the same
  guard (`guard(env, "DRIFT")`), because drift is measured against the committed intent only
  (`c4/evidence/pipeline-drift.txt`).
- **Container:** option A, `teras-c4` with the label rule. `c4/bootstrap.sh` builds the image, re-creates its own
  container, builds the network with C2's scripts, and applies C3 Way 2 with C3's documented command.
- **Exit codes** (every stage, `run.sh` and `pipeline.sh`): `0` success / no changes, `1` rejected, refused or
  failed, `2` could not run, `3` changes pending or drift (reserved for PLAN and DRIFT; M4: APPLY also returns `3`
  when unexpected objects remain, c4/DESIGN.md N7; M6: DRIFT built, `3` for drift or unexpected objects). A Python crash or a Docker
  failure is reported as `2`, never as `1`, so it cannot pass for a rejection.
- The image is built with `--provenance=false`. Without it, every rebuild got a new image ID even when every layer came
  from the cache, because buildx adds a provenance attestation with a new timestamp. This was seen on 2026-12-06: the
  same build, created 2026-12-05 07:43:51 UTC, was reported as `sha256:952c0751…`, then `654ff4ba…`, then
  `c68d846b…`. With `--provenance=false` it stayed `3cb1e9d9…` across rebuilds.

## Evidence

- `c4/evidence/runner-smoke.txt`: bootstrap from the image with `--network none` and no `apk add`, a read-only repo
  except `c4/build`, 10 namespaces, `test_topology.sh` 28/30 (the two known Way 2 checks),
  `check_underlay_health.sh` 4 HEALTHY, and `test_policy.sh` PASS 7 / FAIL 0.
- `c4/evidence/runner-probes.txt`: how `nft`, `ovs-ofctl diff-flows`, VXLAN changes, `ip -d -j` and `ethtool` behave in
  this image (input for PLAN and APPLY).
- `c4/evidence/pipeline-bad-intent.txt`: `pipeline.sh check` passes the commit and the clean flag through, rejected
  intents exit 1, and the live network stays identical.
- `c4/evidence/pipeline-render.txt`: RENDER writes only to `c4/build/`.
- `c1/evidence/tooling.txt`: the exact tool versions in the image.

## Consequences

- Cost: the host needs Docker and a bash (Git Bash on Windows). Pipeline code is split between host scripts (bash)
  and container scripts (sh, Python). A member's `teras-c2` and the pipeline's `teras-c4` are separate copies of the
  network: hand changes in one are not in the other. Re-running bootstrap deletes anything done by hand inside
  `teras-c4`, which is on purpose: the network is rebuilt from the repo.
- The guard trusts the host. Anyone can start `run.sh` with a made-up `COMMIT` by running `docker exec` by hand.
  It protects against mistakes, not against someone bypassing it on purpose. **We will look at this again at M8**:
  whether APPLY should check the commit itself (for example with `git` in the image, or by comparing a hash of the
  rendered files with the committed intent), and whether uncommitted intent should be refused or only warned about
  for `check`.
- We would change this decision if: the lecturer requires the pipeline to run in Linux CI or Codespaces (`git` is then
  available inside, and the guard could move into the image); teammates move their C2/C3 work into the pipeline's
  container; Docker Desktop stops supporting `--network none` with privileged network namespaces; or the "through
  an API" answer (blocker 7) needs a long-running service instead of one-shot stage runs.

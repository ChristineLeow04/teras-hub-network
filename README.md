# Teras Hub — Programmable Network (WIC2005 Mini-Project)

A programmable network for **Teras Hub**, a co-working building in Cyberjaya, with three tenants:

- **startup**: software start-up (VNI 1001)
- **research**: university research group, using the **same IP addresses** as the start-up (VNI 1002)
- **building-iot**: building systems such as CCTV, which no tenant may reach (VNI 1003)

The network is emulated with Linux network namespaces inside Docker.

- One-page design: [docs/design.md](docs/design.md)
- Decision records: [docs/adr/](docs/adr/)

## Address block

We use `10.62.0.0/16` and `fd00:4962::/32` (IPv6 host addresses implemented for Startup and Research; VXLAN and routed underlay still use IPv4), the blocks of **Angel Lim Chuo Koon** (matric number ending in 4962),
the group member with the lowest student ID.

## Team and parts

| Part | Brief title | Folder | Owner |
|---|---|---|---|
| C1 | Intent with a schema | [c1/](c1/) | DaoPhang |
| C2 | Underlay and tenants | [c2/](c2/) | ChristineLeow04 |
| C3 | One job, two ways (access control) | [c3/](c3/) | huiminn7 |
| C4 | A safe change pipeline | [c4/](c4/) | DaoPhang |
| C5 | Monitoring and one automatic fix | [c5/](c5/) | angelim15 |
| C6 | Security | [c6/](c6/) | angelim15 |

Each folder has its own `README.md`, scripts, `tests/` and `evidence/` (real output only).

## Rebuild the network

You need **Docker** (Docker Desktop on Windows, running) and **Git Bash**, or any bash with Docker and Git.
Every required network tool is in the pipeline image. These instructions use generated local dummy API secrets; never commit `c4/.env`.

```sh
git clone https://github.com/ChristineLeow04/teras-hub-network.git
cd teras-hub-network
docker build --provenance=false -t teras-hub-runner:1 c4/runner
{
  printf 'TERAS_API_VIEWER_SECRET='
  docker run --rm --network none teras-hub-runner:1 python3 -c 'import secrets; print(secrets.token_urlsafe(32))'
  printf 'TERAS_API_NETOPS_SECRET='
  docker run --rm --network none teras-hub-runner:1 python3 -c 'import secrets; print(secrets.token_urlsafe(32))'
} > c4/.env
export CONTAINER=teras-c4       # use another name to preserve existing lab containers
bash c4/bootstrap.sh
bash c4/pipeline.sh check
bash c4/pipeline.sh plan
bash c4/pipeline.sh apply
bash c4/pipeline.sh verify
bash c4/pipeline.sh drift
bash c4/pipeline.sh approve
bash c4/api.sh status
bash c4/api.sh run viewer plan
bash c4/api.sh run netops apply  # only the host-approved commit can be applied
bash c4/tests/run_all.sh
```

Recorded run from a fresh clone: [c4/evidence/pipeline-rebuild.txt](c4/evidence/pipeline-rebuild.txt).

## Making a change

Network changes use reviewed, committed intent:

1. Edit `c1/intent/teras-hub.yaml`, run `bash c4/pipeline.sh check`, and commit the intended change.
2. Run `bash c4/pipeline.sh plan` and review the proposed difference.
3. Run `bash c4/pipeline.sh approve` to approve the committed intent on the host.
4. Run `bash c4/api.sh run netops apply` for an authenticated API APPLY. The `viewer` role can PLAN but cannot APPLY.
5. Run `bash c4/pipeline.sh verify` and `bash c4/pipeline.sh drift`.

The CLI remains available for bootstrap, diagnostics and bounded repair. API tokens expire after 900 seconds and can be revoked through the approved intent ([ADR-012](docs/adr/ADR-012-curveball-leaked-api-token.md)).

Bad intent is rejected at CHECK, before anything reaches the network. Details: [c4/README.md](c4/README.md).

## Tests

| What | Command | Expected |
|---|---|---|
| Integrated test suites | `bash c4/tests/run_all.sh` | `RUN_ALL: PASS (24 of 24 suites passed)` (final merged commit `6a8689e`, 21 December 2026) |
| C2 topology | `sh c2/tests/test_topology.sh` (in the container) | `PASS: 30, FAIL: 0` |
| C3 access policy | `sh c3/tests/test_policy.sh` (in the container) | `PASS: 7, FAIL: 0` |
| C5 recovery demo | see [c5/README.md](c5/README.md) | one repair, then 0% loss |
| C6 credential check | `git config --local core.hooksPath c6/hooks` | commit with a token is blocked |

## Group agreement

Agreed by all four members.

**Meetings**
- Weekly check-in after the Friday class (in person), about 30 minutes: what each part finished, what is
  blocked, and what is next.
- Extra online meeting (Google Meet) when a deadline is near or a part is blocked.
- Anyone who cannot attend posts their update in the group chat before the meeting.

**Communication**
- WhatsApp group for daily updates and quick questions; reply within 24 hours.
- Decisions that affect another part are written in the pull request or an ADR, not only in chat.

**Disagreements**
1. Each side explains its view with evidence: a test, a measurement or a source.
2. If still not agreed, the owner of the affected part decides and records it in an ADR.
3. If the choice affects several parts, the group votes; on a tie, we ask the lecturer.

**Git and merging**
- Each member works on a branch for their own part and opens a pull request to `main`.
- Another member reviews each pull request before it is merged; pull requests are merged one at a time,
  and the full tests are run after each merge.
- Nobody pushes directly to `main` or changes another member's part without telling them.
- Passwords and tokens never go into the repository (C6 credential check).

## AI use

Allowed at Level 3 (Open) under the brief. Every member can explain all code in their part, decisions are our own,
and all results in `evidence/` are from real runs.

| Part | Tool | What it did |
|---|---|---|
| C1, C4 | Claude Code (Anthropic) | Wrote scripts, tests and drafts of ADR-001, 004, 007, 008, 009; details in [c1/README.md](c1/README.md) and [c4/README.md](c4/README.md) |
| C2 | ChatGPT (OpenAI) | Assisted with understanding and developing the underlay and VXLAN tenant topology, debugging scripts, improving the IoT bridge compatibility test, and guiding Git/Docker integration testing. Configuration decisions and test execution were reviewed and performed by the owner; results were verified using Docker.  |
| C3 | Claude (Anthropic) | Wrote first versions of the C3 scripts, explained the rules, helped draft the README and ADR-003; details in [c3/README.md](c3/README.md) |
| C5, C6 | ChatGPT (OpenAI) | Helped design and draft the C5 monitoring and route-recovery scripts, the C6 credential check, and their documentation; tests were run and recorded by the owner (**TODO: Angel to confirm**) |
| Group docs | Claude Code (Anthropic) | Drafted this README and [docs/design.md](docs/design.md) |

Client credentials are stored locally in Git-ignored `c4/.env`; the committed `c4/.env.example` uses nonworking placeholders. Historical commits must also be checked before treating a public repository as free of credential exposure.

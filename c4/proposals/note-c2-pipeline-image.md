**Superseded (2026-12-06), not to be sent: the pipeline uses its own container `teras-c4` (ADR-004).**

I've added a pipeline image in `c4/runner/Dockerfile`: alpine:3.20 with everything C2 and C3 install (version-pinned), plus python3, py3-yaml, yanglint and pyang.
Could `teras-c2` be created from it instead of plain `alpine:3.20` + `apk add`? Build it with `docker build -t teras-hub-runner:1 c4/runner`, then run your usual `docker run ... --privileged ...` command with `teras-hub-runner:1` in place of `alpine:3.20`.
Nothing in `c2/` changes, and the setup no longer needs Alpine mirrors at demo time.

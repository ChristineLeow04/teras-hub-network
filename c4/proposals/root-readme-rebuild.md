# Proposal for the group: a "Rebuild the network" section for the root README

From: DaoPhang (C1 + C4). Status: suggestion only. There is no root `README.md` yet, and who creates it is a group
decision (plan blocker 9). This file is not applied anywhere; if the group agrees, the section below can be pasted into
the root README by whoever owns it.

Why: the brief asks that the whole network can be rebuilt from the repository with one documented command (or a short
list). C4 has a tested rebuild: `c4/evidence/pipeline-rebuild.txt` records it run step by step in a fresh clone from
GitHub. The steps are also in `c4/README.md` ("Rebuild from a fresh clone").

---

## Rebuild the network

You need **Docker** (Docker Desktop on Windows, running) and **Git Bash** (from Git for Windows), or any bash with Docker
and Git. Every other tool is inside the pipeline image, which the first command builds (it downloads Alpine packages
once).

```sh
git clone https://github.com/ChristineLeow04/teras-hub-network.git
cd teras-hub-network
bash c4/bootstrap.sh            # build the image, create the network container teras-c4, build the network, apply C3 Way 2
bash c4/pipeline.sh apply       # bring the network to the committed intent (c1/intent/teras-hub.yaml)
bash c4/pipeline.sh verify      # C3 policy test, C2 topology and underlay tests, OVS checks; expect VERIFY OK
bash c4/pipeline.sh drift       # live network vs committed intent; expect "DRIFT: none"
```

- Every change to the network goes through the pipeline: edit and commit `c1/intent/teras-hub.yaml`, then
  `bash c4/pipeline.sh plan`, `bash c4/pipeline.sh apply`, `bash c4/pipeline.sh verify`. Details: `c4/README.md`.
- `bootstrap.sh` never touches a container it did not create (for example `teras-c2`). If you already have a
  `teras-c4`, it replaces it; use `export CONTAINER=<name>` first to keep it.

---

Notes for the group:

- Until `c1-c4` is merged to `main`, the clone needs `--branch c1-c4` (as in `c4/README.md`). The section above is
  written for after the merge.
- C2's own build (`c2/setup_underlay.sh`, `c2/setup_overlays.sh` in `teras-c2`) stays as it is for C2/C3 work;
  `bootstrap.sh` runs those same scripts inside `teras-c4`.

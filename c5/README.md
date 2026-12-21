# C5 Monitoring and route recovery

The monitor displays healthy link counts for R1 and R2, plus packet
loss between the two start-up hosts.

## Run the lab demo

Run from the repository root in Git Bash, with Docker Desktop running.
Use a dedicated C4 lab and run one pipeline operation at a time.

```bash
export CONTAINER=teras-c4-c5-lab
bash c4/bootstrap.sh
bash c4/pipeline.sh apply
bash c4/pipeline.sh verify
```

Skip bootstrap if that lab is already running. Run the recovery script
on the healthy lab, simulate the missing route, then run it again:

```bash
bash c5/recovery-preview.sh --apply
docker exec "$CONTAINER" ip -n r1 route del 10.62.255.1/32 via 10.62.0.1 dev r1-a
bash c5/recovery-preview.sh --apply
```

Expect no repair on the healthy run. After the simulated fault, C5
should request one R1 route repair through C4, pass VERIFY, and show
0% packet loss. Omit `--apply` to preview the proposed repair.

The script checks once per invocation and attempts at most one repair.
It stops if the plan contains any additional change. Continuous
polling and cooldown settings are outside this lab demo.

- [Test results](evidence/recovery-tests.txt)
- [C5 decision record](../docs/adr/ADR-005-c5-route-recovery.md)

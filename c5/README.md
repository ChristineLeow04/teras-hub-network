# C5 Monitoring and route recovery

The monitor displays healthy link counts for R1 and R2 and measures
IPv4 and IPv6 packet loss between the two start-up hosts. It requests
a repair plan only when both R1 links are healthy and IPv4 packet
loss is 100%. IPv6 loss alone does not trigger a repair.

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
The plan must restore R1's route to VTEP A. C5 stops if the plan
includes any other change, including an update to API settings.
With `--apply`, it uses the C4 command line (`apply --reviewed`) and
runs VERIFY. This path does not use an API token ([ADR-012](../docs/adr/ADR-012-curveball-leaked-api-token.md)).
Continuous polling and cooldown settings are outside this lab demo.

- [Original recovery tests](evidence/recovery-tests.txt) predate the IPv6 and API checks in C4.
- [IPv4 and IPv6 monitoring results](evidence/ipv6-monitoring.txt)
- [C5 decision record](../docs/adr/ADR-005-c5-route-recovery.md)

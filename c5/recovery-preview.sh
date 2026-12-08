#!/usr/bin/env bash
set -u

container=${CONTAINER:-teras-c4-c5-lab}
export CONTAINER="$container"

docker exec "$container" sh -c "tr -d '\r' < c5/monitor.sh | sh"
monitor_status=$?

case "$monitor_status" in
    0) echo "C5: No repair requested."; exit 0 ;;
    10) echo "C5: Requesting a repair plan from C4." ;;
    *) echo "C5: Monitor failed. No repair requested."; exit 1 ;;
esac

bash c4/pipeline.sh plan
plan_status=$?
if [ "$plan_status" -ne 3 ]; then
    echo "C5: C4 did not produce a pending repair plan."
    exit 1
fi

docker exec "$container" python3 c5/check_repair_plan.py || exit 1
if [ "${1:-}" != "--apply" ]; then
    echo "C5: Preview passed. No changes applied."
    exit 0
fi

echo "C5: Applying the approved repair. One attempt only."
bash c4/pipeline.sh apply --reviewed || exit 1
bash c4/pipeline.sh verify || exit 1

docker exec "$container" ip netns exec startup-a ping -c 5 -W 1 10.62.10.12 || exit 1
echo "C5: Repair verified. Start-up connectivity restored."
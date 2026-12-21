import json
import sys
from pathlib import Path

expected_command = [
    "ip", "-n", "r1", "route", "replace",
    "10.62.255.1/32", "via", "10.62.0.1",
]

try:
    plan = json.loads(Path("c4/build/plan.json").read_text(encoding="utf-8"))
    actions = plan["actions"]
    writes = plan["writes"]
    allowed = (
        len(actions) == 1
        and actions[0]["op"] == "create"
        and actions[0]["kind"] == "route"
        and not plan["unexpected"]
        and plan["c3_call"] is None
        and len(writes) == 1
        and writes[0]["argv"] == expected_command
    )
except (OSError, ValueError, KeyError, TypeError, IndexError):
    print("C5: Cannot read the C4 plan. Automatic repair stopped.")
    sys.exit(1)

if not allowed:
    print("C5: Plan is outside the allowed repair. Automatic repair stopped.")
    sys.exit(1)

print("C5: Plan contains only the approved R1 route repair.")
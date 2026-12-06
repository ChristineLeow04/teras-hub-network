#!/usr/bin/env python3
"""C4 M2 unit tests for RENDER's own rules (c4/render.py), on intent data in memory.

Each case loads c1/intent/teras-hub.yaml, changes one thing, and calls render.render() directly,
without the C1 gate. That is on purpose: some of these intents are already rejected by YANG or by
semantic_check.py, and RENDER must still refuse them on its own (defence in depth).
Writes nothing. Run in the pipeline image from the repo root:
    docker run --rm --network none -v "${PWD}:/workspace:ro" -w /workspace teras-hub-runner:1 python3 c4/tests/test_render_rules.py
Exit code: 0 if every case behaved as expected, 1 otherwise.
"""
import copy
import os
import sys

sys.dont_write_bytecode = True
REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(REPO, "c4"))
sys.path.insert(0, os.path.join(REPO, "c1"))

import render                      # noqa: E402
from validate import load_yaml     # noqa: E402

INTENT = "c1/intent/teras-hub.yaml"
BASE = load_yaml(os.path.join(REPO, INTENT))
RESULTS = {"PASS": 0, "FAIL": 0}


def report(ok, name, detail):
    key = "PASS" if ok else "FAIL"
    RESULTS[key] += 1
    print(f"{key} {name}: {detail}")


def policy(data):
    return {k: v for k, v, _q in render.render_policy_env(data)}


def expect_refused(name, data, text):
    """render() must raise RenderRefused with a message containing text."""
    try:
        render.render(data, INTENT)
    except render.RenderRefused as e:
        report(text in str(e), name, f"refused: {e}" if text in str(e) else f"refused for another reason: {e}")
        return
    report(False, name, "rendered, but must be refused")


def rename_node(data, old, new):
    """Rename a VTEP everywhere it is referenced (VTEP list, link ends, tenant hosts)."""
    for v in data["underlay"]["vtep"]:
        if v["name"] == old:
            v["name"] = new
    for link in data["underlay"]["link"]:
        for end in link["end"]:
            if end["node"] == old:
                end["node"] = new
    for tenant in data["tenants"]["tenant"]:
        for host in tenant["host"]:
            if host["vtep"] == old:
                host["vtep"] = new


# 1. A and B are the VTEP names in sorted order, not list order.
d = copy.deepcopy(BASE)
d["underlay"]["vtep"].reverse()
same = render.render(d, INTENT) == render.render(BASE, INTENT)
report(same, "vtep list reversed", "same files as the real intent" if same else "files changed with list order")

d = copy.deepcopy(BASE)
rename_node(d, "vtep-a", "z-east")                       # now "vtep-b" sorts before "z-east"
p = policy(d)
ok = (p["VTEP_A_IP"], p["VTEP_B_IP"], p["IOT_PORT_A"], p["IOT_PORT_B"]) == \
     ("10.62.255.2", "10.62.255.1", "vb-iot0", "va-iot0")
report(ok, "vtep-a renamed z-east", f"A=vtep-b, B=z-east: {p['VTEP_A_IP']} {p['VTEP_B_IP']} "
       f"{p['IOT_PORT_A']} {p['IOT_PORT_B']}")

# 2. Exactly two VTEPs.
d = copy.deepcopy(BASE)
d["underlay"]["vtep"].append({"name": "vtep-c", "address": "10.62.255.3", "accept-vxlan-from": ["10.62.255.1"]})
expect_refused("three VTEPs", d, "exactly 2 VTEPs are supported")

d = copy.deepcopy(BASE)
d["underlay"]["vtep"].pop()
expect_refused("one VTEP", d, "exactly 2 VTEPs are supported")

# 3. Exactly one restricted tenant.
d = copy.deepcopy(BASE)
d["access-policy"]["restricted-tenant"].append(
    {"tenant": "startup", "allow": [{"name": "arp", "protocol": "arp"}, {"name": "icmp", "protocol": "icmp"}]})
expect_refused("two restricted tenants", d, "exactly 1 restricted tenant is supported")

# 4. accept-vxlan-from: one address, and the two VTEPs must agree.
d = copy.deepcopy(BASE)
d["underlay"]["vtep"][0]["accept-vxlan-from"] = ["10.62.255.2", "10.62.255.9"]
expect_refused("two accept-vxlan-from addresses", d, "accept-vxlan-from must have exactly one address")

d = copy.deepcopy(BASE)
d["underlay"]["vtep"][0]["accept-vxlan-from"] = ["10.62.255.9"]
expect_refused("peer does not match the other VTEP", d, "they must agree")

d = copy.deepcopy(BASE)
d["underlay"]["vtep"][1]["accept-vxlan-from"] = ["10.62.255.9"]
expect_refused("peer does not match (other side)", d, "they must agree")

# 5. apply.env: IMPLEMENTATION and STATEFUL from access-policy, with the YANG defaults (openflow, true).
for value, want in ((True, "1"), (False, "0"), (None, "1")):
    d = copy.deepcopy(BASE)
    if value is None:
        d["access-policy"].pop("stateful", None)
    else:
        d["access-policy"]["stateful"] = value
    got = dict((k, v) for k, v, _q in render.render_apply_env(d))
    report(got.get("STATEFUL") == want, f"stateful {value}", f"apply.env {got}")
for value, want in (("openflow", "openflow"), ("nftables", "nftables"), (None, "openflow")):
    d = copy.deepcopy(BASE)
    if value is None:
        d["access-policy"].pop("implementation", None)
    else:
        d["access-policy"]["implementation"] = value
    got = render.render_apply_env(d)
    ok = [k for k, _v, _q in got] == ["IMPLEMENTATION", "STATEFUL"] and got[0][1] == want
    report(ok, f"implementation {value}", f"apply.env {got}")

# 6. Routes need exactly one link between a VTEP and a path router.
d = copy.deepcopy(BASE)
extra = copy.deepcopy(d["underlay"]["link"][0])
extra["name"] = "vtep-a-r1-second"
d["underlay"]["link"].append(extra)
expect_refused("two links vtep-a to r1", d, "exactly one link must join vtep-a and r1")

# 7. A value that is not safe in a shell file is refused.
d = copy.deepcopy(BASE)
for t in d["tenants"]["tenant"]:
    if t["name"] == "building-iot":
        t["bridge"] = "br iot;x"
expect_refused("unsafe bridge name", d, "has characters a shell file cannot hold safely")

# 8. Ports are sorted and de-duplicated; ARP/ICMP give no port.
d = copy.deepcopy(BASE)
allow = d["access-policy"]["restricted-tenant"][0]["allow"]
allow += [{"name": "telnet", "protocol": "tcp", "port": 23}, {"name": "rtsp-again", "protocol": "tcp", "port": 554}]
p = policy(d)
report(p["IOT_ALLOWED_TCP_PORTS"] == "23 554", "tcp ports sorted, unique", f'IOT_ALLOWED_TCP_PORTS="{p["IOT_ALLOWED_TCP_PORTS"]}"')

print()
print(f"SUMMARY: PASS {RESULTS['PASS']} / FAIL {RESULTS['FAIL']}")
sys.exit(0 if RESULTS["FAIL"] == 0 else 1)

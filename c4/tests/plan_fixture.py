"""Shared fixture for C4's rules tests (test_plan_rules.py, test_apply_rules.py): the network that the real intent
describes, built in memory from what RENDER produces (no network, no files), and compare() on it with one change.
Moved out of test_plan_rules.py at M4 so the APPLY rules test uses the same live state. Writes nothing."""
import copy
import os
import sys

sys.dont_write_bytecode = True
REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(REPO, "c4"))
sys.path.insert(0, os.path.join(REPO, "c1"))

import constants as K               # noqa: E402
import plan as P                    # noqa: E402
import render                       # noqa: E402
from validate import load_yaml      # noqa: E402

INTENT = load_yaml(os.path.join(REPO, "c1/intent/teras-hub.yaml"))


def rendered(data):
    """What plan.py loads from c4/build/, computed in memory."""
    desired = render.render_desired_state(data)
    routes = render.render_routes(data)
    nft = {v: obj["nftables"] for v, obj in render.render_nft(data).items()}
    flows = render.render_flows(data)
    apply_env = {k: v for k, v, _q in render.render_apply_env(data)}
    policy = {k: v for k, v, _q in render.render_policy_env(data)}
    return desired, routes, nft, len(flows), apply_env, policy


def perfect_live(desired, routes, nft):
    """A live state that matches the desired state exactly (the shape live.read_live() returns)."""
    live = {"namespaces": list(desired["namespaces"]), "links": {}, "addresses": {}, "routes": {},
            "sysctls": {}, "ovs": {}, "nft": {}, "tx_checksum": {}}
    for ns in desired["namespaces"]:
        live["links"][ns] = {}
        live["addresses"][ns] = []
        live["routes"][ns] = [{"dst": "10.62.0.0/30", "gateway": None, "metric": None, "protocol": "kernel",
                               "dev": "x"}]
    for x in desired["links"]:
        live["links"][x["ns"]][x["name"]] = {"kind": x["kind"], "mtu": x["mtu"] or 1500, "master": x["master"],
                                             "up": True, "vxlan": copy.deepcopy(x["vxlan"])}
    for a in desired["addresses"]:
        live["addresses"][a["ns"]].append((a["dev"], a["address"]))
    for ns, dst, gw, metric in routes:
        live["routes"][ns].append({"dst": dst, "gateway": gw, "metric": metric, "protocol": None, "dev": "x"})
    for s in desired["sysctls"]:
        live["sysctls"][(s["ns"], s["key"])] = s["value"]
    for o in desired["c3"]["ovs"]:
        live["links"][o["vtep"]][o["bridge"]] = {"kind": "tun", "mtu": 1450, "master": None, "up": True,
                                                 "vxlan": None}
        live["links"][o["vtep"]][K.OVS_DATAPATH_DEVICE] = {"kind": "tun", "mtu": 1500, "master": None,
                                                           "up": False, "vxlan": None}
        live["ovs"][o["vtep"]] = {"ovsdb": True, "vswitchd": True, "bridges": [o["bridge"]], "fail_mode": "secure",
                                  "controller": [], "datapath_type": "netdev", "ports": list(o["ports"]),
                                  "flow_diff": []}
        live["nft"][o["vtep"]] = (["inet c3_underlay"], copy.deepcopy(nft[o["vtep"]]))
    for t in desired["c3"]["tx_checksum_off"]:
        live["tx_checksum"][(t["ns"], t["dev"])] = "off"
    return live


BASE = rendered(INTENT)


def run(change_live=None, data=None, c3_policy=None, apply_env=None):
    """compare() on the real intent (or data), with one change to the perfect live state."""
    desired, routes, nft, nflows, env, policy = rendered(data) if data is not None else copy.deepcopy(BASE)
    live = perfect_live(*copy.deepcopy(BASE[:3]))
    if change_live:
        change_live(live)
    plan = P.compare(desired, routes, nft, nflows, apply_env or env, policy,
                     c3_policy if c3_policy is not None else dict(BASE[5]), live)
    return plan

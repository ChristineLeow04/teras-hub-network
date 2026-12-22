#!/usr/bin/env python3
"""C4 M3 unit tests for PLAN's comparison (c4/plan.py compare()) and its read-only rule (c4/live.py).

No network: the "live" state is built in memory from what RENDER produces for c1/intent/teras-hub.yaml (a
network that matches the intent exactly), then one thing is changed per case. Each case checks the exact
plan lines or refusal reasons. Writes nothing. Run in the pipeline image from the repo root:
    docker run --rm --network none -v "${PWD}:/workspace:ro" -w /workspace teras-hub-runner:1 python3 c4/tests/test_plan_rules.py
Exit code: 0 if every case behaved as expected, 1 otherwise.
"""
import copy
import os
import sys

sys.dont_write_bytecode = True
REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(REPO, "c4"))
sys.path.insert(0, os.path.join(REPO, "c1"))
sys.path.insert(0, os.path.join(REPO, "c4", "tests"))

import constants as K               # noqa: E402
import live as L                    # noqa: E402
import plan as P                    # noqa: E402

from plan_fixture import INTENT     # noqa: E402
RESULTS = {"PASS": 0, "FAIL": 0}


def report(ok, name, detail):
    key = "PASS" if ok else "FAIL"
    RESULTS[key] += 1
    print(f"{key} {name}: {detail}")


from plan_fixture import BASE, perfect_live, rendered, run   # noqa: E402,F401  (shared with test_apply_rules.py)


def lines(plan):
    out = []
    for a in plan.actions:
        sym, word = P.OPS[a["op"]]
        out.append(f"{sym} {word} {a['kind']} {a['key']}" + (f"  {a['detail']}" if a["detail"] else "")
                   + ("   [C3 area]" if a["area"] == "C3" else ""))
    return out


def expect(name, plan, want_lines, refusals=()):
    """The plan must have exactly want_lines (as printed, without padding) and the refusals containing
    each text in refusals (and no other refusal)."""
    got = lines(plan)
    ok = got == list(want_lines) and len(plan.refusals) == len(refusals) and \
        all(any(t in r for r in plan.refusals) for t in refusals)
    detail = "; ".join(got) if got else "no changes"
    if plan.refusals:
        detail += " | refused: " + " || ".join(plan.refusals)
    report(ok, name, detail)


# 1. A network that matches the intent: nothing to do.
p = run()
expect("live equals intent", p, [])
report(p.unchanged > 100, "unchanged count", f"{p.unchanged} resources unchanged")

# 2. The five hand changes of plan section 5.8 / DESIGN section 8: exactly one line each.
def standalone(live): live["ovs"]["vtep-b"]["fail_mode"] = "standalone"
expect("fail-mode standalone on vtep-b", run(standalone),
       ["~ update ovs-bridge vtep-b/ovs-iot  fail-mode standalone -> secure   [C3 area]"])

TELNET = "table=1 priority=90,ct_state=+new+trk,tcp,tp_dst=23 actions=ct(commit),NORMAL"
def telnet(live): live["ovs"]["vtep-a"]["flow_diff"] = [("-", TELNET)]
expect("telnet flow added on vtep-a", run(telnet), [f"- delete flow vtep-a/ovs-iot  {TELNET}   [C3 area]"])

def metric50(live):
    live["routes"]["vtep-a"].append({"dst": "10.62.255.2/32", "gateway": "10.62.0.10", "metric": 50,
                                     "protocol": None, "dev": "a-r2"})
expect("extra route metric 50 on vtep-a", run(metric50),
       ["- delete route vtep-a 10.62.255.2/32 via 10.62.0.10 metric 50"])

def no_peer_rule(live):
    objs = live["nft"]["vtep-a"][1]
    objs[:] = [o for o in objs if not ("rule" in o and o["rule"]["comment"] == K.NFT_PEER_COMMENT)]
expect("VTEP peer rule deleted on vtep-a", run(no_peer_rule),
       ['+ create nft-rule vtep-a/inet c3_underlay/input  "c3: VXLAN from unknown VTEP"   [C3 area]'])

def extra_chain(live):
    live["nft"]["vtep-a"][1].append({"chain": {"family": "inet", "table": "c3_underlay", "name": "extra"}})
expect("extra chain in c3_underlay", run(extra_chain),
       ["! unexpected nft-chain vtep-a/inet c3_underlay/extra  (not managed; not deleted)"])

def changed_rules(live):                      # both C3 rules changed by hand on vtep-a (peer address, VNI set)
    for o in live["nft"]["vtep-a"][1]:
        r = o.get("rule")
        if r and r["comment"] == K.NFT_PEER_COMMENT:
            r["expr"][1]["match"]["right"] = "10.62.255.9"
        elif r and r["comment"] == K.NFT_VNI_COMMENT:
            r["expr"][1]["match"]["right"] = {"set": [1001, 1002]}
expect("two changed nft rules: each one's create and delete printed next to each other (M3 answer 4)",
       run(changed_rules),
       ['+ create nft-rule vtep-a/inet c3_underlay/input  "c3: VXLAN from unknown VTEP"   [C3 area]',
        '- delete nft-rule vtep-a/inet c3_underlay/input  "c3: VXLAN from unknown VTEP"   [C3 area]',
        '+ create nft-rule vtep-a/inet c3_underlay/input  "c3: unknown VNI"   [C3 area]',
        '- delete nft-rule vtep-a/inet c3_underlay/input  "c3: unknown VNI"   [C3 area]'])

# 3. Routes: a metric change on the same gateway is one update (Q6); a missing route is created.
def metric250(live):
    for r in live["routes"]["vtep-a"]:
        if r["gateway"] == "10.62.0.10":
            r["metric"] = 250
expect("metric 200 -> 250 is one update", run(metric250),
       ["~ update route vtep-a 10.62.255.2/32 via 10.62.0.10  metric 250 -> 200"])

def no_r1_route(live):
    live["routes"]["r1"] = [r for r in live["routes"]["r1"] if r["dst"] != "10.62.255.1/32"]
expect("missing router route", run(no_r1_route), ["+ create route r1 10.62.255.1/32 via 10.62.0.1"])

def other_route(live):
    live["routes"]["r2"].append({"dst": "10.99.0.0/16", "gateway": "10.62.0.9", "metric": None, "protocol": None,
                                 "dev": "r2-a"})
expect("route not to a VTEP: unexpected", run(other_route),
       ["! unexpected route r2 10.99.0.0/16 via 10.62.0.9  (not managed; not deleted)"])

# 4. Devices: unexpected ones are reported, never deleted (N5); bridges are created; veths need a rebuild.
def rogue(live):
    live["links"]["r2"]["rogue"] = {"kind": "vxlan", "mtu": 1500, "master": None, "up": False, "vxlan": {}}
expect("rogue VXLAN in r2", run(rogue), ["! unexpected vxlan r2/rogue  (not managed; not deleted)"])

def no_bridge(live): del live["links"]["vtep-b"]["br-rs"]
expect("bridge missing: create", run(no_bridge), ["+ create bridge vtep-b/br-rs"])

def no_veth(live): del live["links"]["r1"]["r1-a"]
expect("veth missing: needs rebuild", run(no_veth), [], refusals=["needs rebuild: veth interface r1-a"])

def no_ns(live):
    live["namespaces"].remove("research-b")
expect("namespace missing: needs rebuild", run(no_ns), [], refusals=["needs rebuild: namespace research-b"])

def extra_ns(live):
    live["namespaces"].append("c4-probe")
    live["links"]["c4-probe"] = {}
expect("extra namespace", run(extra_ns), ["! unexpected namespace c4-probe  (not managed; not deleted)"])

def link_attrs(live):
    live["links"]["vtep-a"]["va-st0"]["master"] = None
    live["links"]["vtep-a"]["va-iot0"]["master"] = "br-iot"
    live["links"]["startup-a"]["st-a0"]["mtu"] = 1500
    live["links"]["vtep-b"]["vx-rs"]["up"] = False
expect("master, mtu, down", run(link_attrs),
       ["~ update link startup-a/st-a0  mtu 1500 -> 1450",
        "~ update link vtep-a/va-st0  master none -> br-st",
        "~ update link vtep-b/vx-rs  down -> up",
        "~ update link vtep-a/va-iot0  master br-iot -> none   [C3 area]"])

# 5. VXLAN: a VNI change is delete and re-create (probe 3).
d = copy.deepcopy(INTENT)
d["tenants"]["tenant"][0]["vni"] = 1005
d["access-policy"]["allowed-vni"] = [1005, 1002, 1003]
p = run(data=d, c3_policy=dict(BASE[5]))
want = ["~ update vxlan vtep-a/vx-st  id 1001 -> 1005 (delete and re-create)",
        "~ update vxlan vtep-b/vx-st  id 1001 -> 1005 (delete and re-create)"]
# C3 supports POLICY_ENV, so the VNI change can now be planned.
report(lines(p)[:2] == want and not p.refusals and p.c3_call is not None,
       "VNI 1001 -> 1005: supported",
       "; ".join(lines(p)) + " | refusals: " + " || ".join(p.refusals))

# 6. Policy change while C3's apply.sh cannot read POLICY_ENV (N3, P3).
d = copy.deepcopy(INTENT)
d["access-policy"]["restricted-tenant"][0]["allow"].append({"name": "telnet", "protocol": "tcp", "port": 23})
ADD23 = "table=1 priority=90,ct_state=+new+trk,tcp,tp_dst=23 actions=ct(commit),NORMAL"
def missing23(live):
    for v in ("vtep-a", "vtep-b"):
        live["ovs"][v]["flow_diff"] = [("+", ADD23)]
K.C3_POLICY_ENV_SUPPORTED = False
p = run(missing23, data=d)
expect("TCP 23 added: refused", p,
       [f"+ create flow vtep-a/ovs-iot  {ADD23}   [C3 area]", f"+ create flow vtep-b/ovs-iot  {ADD23}   [C3 area]"],
       refusals=["policy change needs c3-policy-env-override.diff (C3)"])
report("IOT_ALLOWED_TCP_PORTS (rendered '23 554', c3/policy.env '554')" in p.refusals[0] if p.refusals else False,
       "TCP 23 refusal names the key", p.refusals[0] if p.refusals else "no refusal")
K.C3_POLICY_ENV_SUPPORTED = True
p = run(missing23, data=d)
report(not p.refusals and len(p.changes()) == 2, "TCP 23 with C3_POLICY_ENV_SUPPORTED True: not refused",
       "; ".join(lines(p)) or "no changes")

# A C3-area change with the policy values equal to c3/policy.env is not refused (APPLY calls C3's script as is).
expect("C3-area change, policy equal: not refused", run(standalone),
       ["~ update ovs-bridge vtep-b/ovs-iot  fail-mode standalone -> secure   [C3 area]"])

# Re-creating vx-iot schedules C3's script too (N12): with a differing policy, refused.
def vxiot_remote(live): live["links"]["vtep-a"]["vx-iot"]["vxlan"]["remote"] = "10.62.255.9"
K.C3_POLICY_ENV_SUPPORTED = False
p = run(vxiot_remote, c3_policy=dict(BASE[5], IOT_ALLOWED_TCP_PORTS="80"))
expect("vx-iot re-created, policy differs: refused without POLICY_ENV support (N12)", p,
       ["~ update vxlan vtep-a/vx-iot  remote 10.62.255.9 -> 10.62.255.2 (delete and re-create)"],
       refusals=["policy change needs c3-policy-env-override.diff (C3)"])
K.C3_POLICY_ENV_SUPPORTED = True

# 7. Fields C3 hard-codes, nftables, and every reason printed at once (N11).
d = copy.deepcopy(INTENT)
d["underlay"]["vxlan-dstport"] = 4790
def no_ns2(live): live["namespaces"].remove("r2")
p = run(no_ns2, data=d)
report(len(p.refusals) == 2 and any("not supported by C3's apply.sh; needs a C3 change: underlay vxlan-dstport is 4790"
                                    in r for r in p.refusals)
       and any("needs rebuild: namespace r2" in r for r in p.refusals),
       "dstport 4790 + missing r2: both reasons", " || ".join(p.refusals))
p = run(apply_env={"IMPLEMENTATION": "nftables", "STATEFUL": "1"})
expect("implementation nftables: refused", p, [], refusals=["implementation nftables not supported"])

# 8. Other C3-area objects.
def c3iot(live): live["nft"]["vtep-b"][0].append("netdev c3_iot")
expect("Way 1 leftover netdev c3_iot", run(c3iot),
       ["- delete nft-table vtep-b/netdev c3_iot  (Way 1 leftover; C3's apply.sh deletes it)   [C3 area]"])

def extra_port(live): live["ovs"]["vtep-a"]["ports"].append("eth9")
expect("extra ovs-iot port", run(extra_port), ["! unexpected ovs-port vtep-a/ovs-iot/eth9  (not managed; not deleted)"])

def vswitchd_down(live):
    live["ovs"]["vtep-b"].update({"vswitchd": False, "flow_diff": None})
expect("ovs-vswitchd down", run(vswitchd_down), ["+ create ovs-daemon vtep-b/ovs-vswitchd  (not running)   [C3 area]"])

def tx_on(live): live["tx_checksum"][("iot-b", "iot-b0")] = "on"
expect("TX checksum on", run(tx_on), ["~ update tx-checksum iot-b/iot-b0  on -> off   [C3 area]"])

def addrs(live):
    live["addresses"]["research-a"] = [(d, a) for d, a in live["addresses"]["research-a"]
                                       if (d, a) != ("rs-a0", "10.62.10.11/24")]   # M10a: the IPv4 address only
    live["addresses"]["r1"].append(("r1-a", "10.62.0.99/30"))         # on an interface the intent names: owned
    live["addresses"]["vtep-b"].append(("br-st", "192.0.2.1/24"))     # a bridge the intent names: owned
    live["addresses"]["vtep-a"].append(("lo", "10.62.255.99/32"))     # lo is not named by the intent
    live["links"]["r2"]["dummy0"] = {"kind": "dummy", "mtu": 1500, "master": None, "up": True, "vxlan": None}
    live["addresses"]["r2"].append(("dummy0", "198.51.100.1/24"))     # an interface not in the intent
expect("addresses: missing = create; extra on a named interface = delete; on lo or another interface = unexpected",
       run(addrs),
       ["+ create address research-a/rs-a0  10.62.10.11/24",
        "- delete address r1/r1-a  10.62.0.99/30",
        "- delete address vtep-b/br-st  192.0.2.1/24",
        "! unexpected dummy r2/dummy0  (not managed; not deleted)",
        "! unexpected address r2/dummy0  198.51.100.1/24 (not managed; not deleted)",
        "! unexpected address vtep-a/lo  10.62.255.99/32 (not managed; not deleted)"])

# M4 answer on lo: the VTEP /32 is on lo (c2/setup_underlay.sh:54-55) and in desired-state.json, so it is owned:
# missing = "+ create address" (the other extra address on lo above stays unexpected).
def no_vtep_ip(live):
    live["addresses"]["vtep-b"] = [(d, a) for d, a in live["addresses"]["vtep-b"] if a != "10.62.255.2/32"]
expect("VTEP /32 missing from lo = create", run(no_vtep_ip), ["+ create address vtep-b/lo  10.62.255.2/32"])
report(any(a == {"ns": "vtep-a", "dev": "lo", "address": "10.62.255.1/32"} for a in BASE[0]["addresses"]),
       "VTEP /32 in desired-state.json", "vtep-a lo 10.62.255.1/32 is in desired-state.json addresses")

def ipfwd(live): live["sysctls"][("r2", "net.ipv4.ip_forward")] = "0"
expect("ip_forward 0 on r2", run(ipfwd), ["~ update sysctl r2 net.ipv4.ip_forward  0 -> 1"])

# M3 answer 3: a planned create that has the identity of an unexpected device looks like a rename: refused.
def vx_renamed(live):
    live["links"]["vtep-a"]["vx-old"] = live["links"]["vtep-a"].pop("vx-st")
expect("VXLAN renamed (same VNI as an unexpected device): refused", run(vx_renamed),
       ["+ create vxlan vtep-a/vx-st  id 1001 local 10.62.255.1 remote 10.62.255.2 dstport 4789 mtu 1450",
        "! unexpected vxlan vtep-a/vx-old  (not managed; not deleted)"],
       refusals=["vxlan vtep-a/vx-st looks like a rename of vx-old: needs rebuild (same VNI 1001"])

def br_renamed(live):
    links = live["links"]["vtep-b"]
    links["br-old"] = links.pop("br-rs")
    for d in links.values():
        if d["master"] == "br-rs":
            d["master"] = "br-old"
expect("bridge renamed (same member ports as an unexpected bridge): refused", run(br_renamed),
       ["+ create bridge vtep-b/br-rs",
        "~ update link vtep-b/vb-rs0  master br-old -> br-rs",
        "~ update link vtep-b/vx-rs  master br-old -> br-rs",
        "! unexpected bridge vtep-b/br-old  (not managed; not deleted)"],
       refusals=["bridge vtep-b/br-rs looks like a rename of br-old: needs rebuild (same member ports vb-rs0, vx-rs"])

def vx_other_vni(live):
    old = live["links"]["vtep-a"].pop("vx-st")
    live["links"]["vtep-a"]["vx-new"] = dict(old, master=None, vxlan=dict(old["vxlan"], id=4242))
expect("VXLAN missing and an unexpected VXLAN with another VNI: no rename, not refused", run(vx_other_vni),
       ["+ create vxlan vtep-a/vx-st  id 1001 local 10.62.255.1 remote 10.62.255.2 dstport 4789 mtu 1450",
        "! unexpected vxlan vtep-a/vx-new  (not managed; not deleted)"])

# M4 (DaoPhang's M4 answer 1): PLAN gives each C2-area change its exact write commands, in write order
# (constants.APPLY_STEPS), and the one call of C3's script; APPLY runs exactly these (plan.json "writes", "c3_call").
def writes_text(plan):
    return [P.command_text(w["argv"]) for w in P.writes(plan)]

def call_text(plan):
    return None if plan.c3_call is None else P.command_text(plan.c3_call["argv"], plan.c3_call["env"])

def expect_writes(name, plan, want_writes, want_call=None):
    got = writes_text(plan)
    ok = got == list(want_writes) and call_text(plan) == want_call and not plan.refusals
    report(ok, name, " | ".join(got) + f" || C3 call: {call_text(plan)}"
           + (" || refused: " + " || ".join(plan.refusals) if plan.refusals else ""))

C3_CALL = "STATEFUL=1 POLICY_ENV=/workspace/c4/build/policy.env sh c3/way2-openflow/apply.sh"
expect_writes("commands: live equals intent = no command, no C3 call", run(), [])

d = copy.deepcopy(INTENT)
d["underlay"]["path"][1]["metric"] = 250                          # the R2 demo: intent r2 200 -> 250
p = run(data=d)
expect("commands: intent r2 metric 250 = two updates (one per VTEP)", p,
       ["~ update route vtep-a 10.62.255.2/32 via 10.62.0.10  metric 200 -> 250",
        "~ update route vtep-b 10.62.255.1/32 via 10.62.0.13  metric 200 -> 250"])
expect_writes("commands: metric update = replace with the new metric, then delete the old route (Q6)", p,
              ["ip -n vtep-a route replace 10.62.255.2/32 via 10.62.0.10 metric 250",
               "ip -n vtep-a route del 10.62.255.2/32 via 10.62.0.10 metric 200",
               "ip -n vtep-b route replace 10.62.255.1/32 via 10.62.0.13 metric 250",
               "ip -n vtep-b route del 10.62.255.1/32 via 10.62.0.13 metric 200"])

def no_st(live):                                                   # tenant startup gone from vtep-a
    del live["links"]["vtep-a"]["br-st"]
    del live["links"]["vtep-a"]["vx-st"]
    live["links"]["vtep-a"]["va-st0"]["master"] = None
expect_writes("commands: bridge before the VXLAN and port that join it (steps 2, 3, 4)", run(no_st),
              ["ip -n vtep-a link add br-st type bridge", "ip -n vtep-a link set br-st up",
               "ip -n vtep-a link add vx-st type vxlan id 1001 local 10.62.255.1 remote 10.62.255.2 dstport 4789",
               "ip -n vtep-a link set vx-st mtu 1450 master br-st", "ip -n vtep-a link set vx-st up",
               "ip -n vtep-a link set va-st0 master br-st"])

expect_writes("commands: vx-iot re-created = del, add, mtu WITHOUT master (C3 adds it to ovs-iot, N12), up; "
              "then C3's script", run(vxiot_remote),
              ["ip -n vtep-a link del vx-iot",
               "ip -n vtep-a link add vx-iot type vxlan id 1003 local 10.62.255.1 remote 10.62.255.2 dstport 4789",
               "ip -n vtep-a link set vx-iot mtu 1450", "ip -n vtep-a link set vx-iot up"], C3_CALL)

expect_writes("commands: link mtu, master, up (C2 area); the IoT port's master is C3's (no command)",
              run(link_attrs),
              ["ip -n startup-a link set st-a0 mtu 1450", "ip -n vtep-a link set va-st0 master br-st",
               "ip -n vtep-b link set vx-rs up"], C3_CALL)

def mixed(live):                                                   # one of each step, in a scrambled order
    live["routes"]["r1"] = [r for r in live["routes"]["r1"] if r["dst"] != "10.62.255.1/32"]
    live["addresses"]["r1"].append(("r1-a", "10.62.0.99/30"))
    live["addresses"]["research-a"] = [(x, a) for x, a in live["addresses"]["research-a"]
                                       if (x, a) != ("rs-a0", "10.62.10.11/24")]   # M10a: the IPv4 address only
    live["sysctls"][("r2", "net.ipv4.ip_forward")] = "0"
    del live["links"]["vtep-b"]["br-rs"]
    live["links"]["vtep-b"]["vb-rs0"]["master"] = None
    live["links"]["vtep-b"]["vx-rs"]["master"] = None
expect_writes("commands: write order sysctl, bridge, link, address create, address delete, route create", run(mixed),
              ["ip netns exec r2 sysctl -qw net.ipv4.ip_forward=1",
               "ip -n vtep-b link add br-rs type bridge", "ip -n vtep-b link set br-rs up",
               "ip -n vtep-b link set vb-rs0 master br-rs", "ip -n vtep-b link set vx-rs master br-rs",
               "ip -n research-a addr replace 10.62.10.11/24 dev rs-a0",
               "ip -n r1 addr del 10.62.0.99/30 dev r1-a",
               "ip -n r1 route replace 10.62.255.1/32 via 10.62.0.1"])

def wrong_gw(live):                                                # r1's route to vtep-a via a wrong gateway
    for r in live["routes"]["r1"]:
        if r["dst"] == "10.62.255.1/32":
            r["gateway"] = "10.62.0.99"
p = run(wrong_gw)
expect("route via a wrong gateway, same metric: create, and the delete has no command", p,
       ["+ create route r1 10.62.255.1/32 via 10.62.0.1",
        "- delete route r1 10.62.255.1/32 via 10.62.0.99  (no route del: the route replace with no metric replaces it "
        "(same destination and metric))"])
expect_writes("commands: that route replace replaces the old route (destination + metric), so no route del", p,
              ["ip -n r1 route replace 10.62.255.1/32 via 10.62.0.1"])
d = copy.deepcopy(INTENT)                                         # paths swapped: r1 backup 200, r2 primary 100
d["underlay"]["path"][0]["metric"] = 200
d["underlay"]["path"][1]["metric"] = 100
p = run(data=d)
expect("paths swapped: 4 updates; no route del, because each old metric is written by the other replace", p,
       ["~ update route vtep-a 10.62.255.2/32 via 10.62.0.10  metric 200 -> 100 (no route del: the route replace of "
        "metric 200 replaces it (same destination and metric))",
        "~ update route vtep-a 10.62.255.2/32 via 10.62.0.2  metric 100 -> 200 (no route del: the route replace of "
        "metric 100 replaces it (same destination and metric))",
        "~ update route vtep-b 10.62.255.1/32 via 10.62.0.13  metric 200 -> 100 (no route del: the route replace of "
        "metric 200 replaces it (same destination and metric))",
        "~ update route vtep-b 10.62.255.1/32 via 10.62.0.5  metric 100 -> 200 (no route del: the route replace of "
        "metric 100 replaces it (same destination and metric))"])
expect_writes("commands: paths swapped = only the 4 route replaces (probe_route_replace.sh D: a del would fail)", p,
              ["ip -n vtep-a route replace 10.62.255.2/32 via 10.62.0.10 metric 100",
               "ip -n vtep-a route replace 10.62.255.2/32 via 10.62.0.2 metric 200",
               "ip -n vtep-b route replace 10.62.255.1/32 via 10.62.0.13 metric 100",
               "ip -n vtep-b route replace 10.62.255.1/32 via 10.62.0.5 metric 200"])
expect_writes("commands: extra route metric 50 = route del", run(metric50),
              ["ip -n vtep-a route del 10.62.255.2/32 via 10.62.0.10 metric 50"])

expect_writes("commands: C3-area change only = no C2 command, one call of C3's script with STATEFUL from apply.env",
              run(telnet), [], C3_CALL)
expect_writes("commands: STATEFUL=0 in apply.env is passed as it is", run(telnet, apply_env={"IMPLEMENTATION": "openflow",
              "STATEFUL": "0"}), [], "STATEFUL=0 POLICY_ENV=/workspace/c4/build/policy.env sh c3/way2-openflow/apply.sh")
p = run(telnet, apply_env={"IMPLEMENTATION": "openflow"})
report(any("apply.env has no STATEFUL" in r for r in p.refusals), "commands: no STATEFUL in apply.env: refused",
       " || ".join(p.refusals) or "not refused")
expect_writes("commands: unexpected objects only = no command, no C3 call", run(extra_chain), [])

# 9b. M10a: IPv6 for tenant hosts (CLAUDE.md "IPv6 dual-stack", tenant-only half).
import render as R                  # noqa: E402
desired6 = BASE[0]
v6 = sorted((a["ns"], a["dev"], a["address"]) for a in desired6["addresses"] if ":" in a["address"])
want6 = sorted([(ns, "lo", "::1/128") for ns in desired6["namespaces"]] +
               [("startup-a", "st-a0", "fd00:4962:10::11/64"), ("startup-b", "st-b0", "fd00:4962:10::12/64"),
                ("research-a", "rs-a0", "fd00:4962:10::11/64"), ("research-b", "rs-b0", "fd00:4962:10::12/64"),
                ("iot-a", "iot-a0", "fd00:4962:30::11/64"), ("iot-b", "iot-b0", "fd00:4962:30::12/64")])
report(v6 == want6, "M10a desired-state: ::1/128 on every lo, IPv6 on every tenant host (IoT since ADR-011 stage 2)",
       f"{len(v6)} IPv6 addresses: " + ", ".join(f"{n}/{d} {a}" for n, d, a in v6 if d != "lo"))

odd = copy.deepcopy(INTENT)                 # the same addresses in other text forms (as good-ipv6-text-forms.yaml)
for t in odd["tenants"]["tenant"]:
    for h in t["host"]:
        if h.get("ipv6-address") == "fd00:4962:10::11":
            h["ipv6-address"] = "FD00:4962:10::11"
        elif h.get("ipv6-address") == "fd00:4962:10::12":
            h["ipv6-address"] = "Fd00:4962:0010:0000:0000:0000:0000:0012"
report(R.render_desired_state(odd)["addresses"] == desired6["addresses"], "M10a canonical text: upper case and "
       "unshortened IPv6 in the intent render the same as the short lower-case form", "desired-state addresses equal")

def no_v6(live):
    live["addresses"]["startup-a"] = [(d, a) for d, a in live["addresses"]["startup-a"] if a != "fd00:4962:10::11/64"]
p6 = run(no_v6)
expect("M10a host IPv6 missing = create", p6, ["+ create address startup-a/st-a0  fd00:4962:10::11/64"])
expect_writes("M10a commands: IPv6 create = addr replace only (no IPv4 address, no route)", p6,
              ["ip -n startup-a addr replace fd00:4962:10::11/64 dev st-a0"])

def extra_v6(live):
    live["addresses"]["startup-a"].append(("st-a0", "fd00:4962:10::99/64"))
p6 = run(extra_v6)
expect("M10a extra IPv6 on a host interface = delete", p6, ["- delete address startup-a/st-a0  fd00:4962:10::99/64"])
expect_writes("M10a commands: IPv6 delete = addr del only (no IPv4 address, no route)", p6,
              ["ip -n startup-a addr del fd00:4962:10::99/64 dev st-a0"])

def no_v6_iot(live):                      # ADR-011 stage 2: building-iot has IPv6 in the intent
    live["addresses"]["iot-a"] = [(d, a) for d, a in live["addresses"]["iot-a"] if a != "fd00:4962:30::11/64"]
p6 = run(no_v6_iot)
expect("ADR-011 stage 2: IoT host IPv6 missing = create", p6, ["+ create address iot-a/iot-a0  fd00:4962:30::11/64"])
expect_writes("ADR-011 stage 2 commands: IoT IPv6 create = addr replace only", p6,
              ["ip -n iot-a addr replace fd00:4962:30::11/64 dev iot-a0"])

def extra_v6_iot(live):
    live["addresses"]["iot-a"].append(("iot-a0", "fd00:4962:30::99/64"))
expect("ADR-011 stage 2: extra IPv6 on an IoT host = delete", run(extra_v6_iot),
       ["- delete address iot-a/iot-a0  fd00:4962:30::99/64"])

no6 = copy.deepcopy(INTENT)               # a tenant without IPv6 is still allowed (the leaf is optional)
for t in no6["tenants"]["tenant"]:
    if t["name"] == "building-iot":
        for h in t["host"]:
            h.pop("ipv6-address"), h.pop("ipv6-prefix-length")
got6 = [a for a in R.render_desired_state(no6)["addresses"] if a["ns"].startswith("iot-") and a["dev"] != "lo"]
report(sorted(a["address"] for a in got6) == ["10.62.30.11/24", "10.62.30.12/24"],
       "ADR-011 stage 2: building-iot without IPv6 in the intent renders IPv4 only", f"{got6}")

def no_lo6(live):
    live["addresses"]["r2"] = [(d, a) for d, a in live["addresses"]["r2"] if a != "::1/128"]
expect("M10a ::1/128 missing from lo = create", run(no_lo6), ["+ create address r2/lo  ::1/128"])

def extra_lo6(live):
    live["addresses"]["vtep-a"].append(("lo", "fd00:4962:ff::1/128"))
expect("M10a another IPv6 on lo = unexpected (M10b adds the VTEP loopback)", run(extra_lo6),
       ["! unexpected address vtep-a/lo  fd00:4962:ff::1/128 (not managed; not deleted)"])

def v4_and_v6(live):                       # an IPv4 change and an IPv6 change on the same interface
    live["addresses"]["research-a"] = [(d, a) for d, a in live["addresses"]["research-a"]
                                       if a != "fd00:4962:10::11/64"]
    live["addresses"]["research-a"].append(("rs-a0", "10.62.10.99/24"))
expect_writes("M10a IPv4 and IPv6 on one interface: each is its own action (the IPv6 create does not touch IPv4)",
              run(v4_and_v6), ["ip -n research-a addr replace fd00:4962:10::11/64 dev rs-a0",
                               "ip -n research-a addr del 10.62.10.99/24 dev rs-a0"])

# live.read_addresses() on real "ip -j" output (shapes from M10a step 0): IPv4 unchanged, fe80:: skipped, ::1 kept,
# a tentative address listed, IPv6 in c4/ipv6.py's text form.
SAMPLE = {
    ("-4",): [{"ifname": "lo", "addr_info": [{"family": "inet", "local": "127.0.0.1", "prefixlen": 8, "scope": "host"}]},
              {"ifname": "st-a0", "addr_info": [{"family": "inet", "local": "10.62.10.11", "prefixlen": 24,
                                                 "scope": "global"}]}],
    ("-6",): [{"ifname": "lo", "addr_info": [{"family": "inet6", "local": "::1", "prefixlen": 128, "scope": "host",
                                              "protocol": "kernel_lo"}]},
              {"ifname": "st-a0", "addr_info": [
                  {"family": "inet6", "local": "fd00:4962:10::11", "prefixlen": 64, "scope": "global",
                   "tentative": True},
                  {"family": "inet6", "local": "fd00:4962:10:0:0:0:0:99", "prefixlen": 64, "scope": "global"},
                  {"family": "inet6", "local": "fe80::8051:42ff:feae:da27", "prefixlen": 64, "scope": "link",
                   "protocol": "kernel_ll"}]}],
}
seen = []
real_json = L._json
L._json = lambda argv, vtep=None: (seen.append(argv), SAMPLE[(argv[3],)])[1]
try:
    got = L.read_addresses("startup-a")
finally:
    L._json = real_json
want = [("lo", "127.0.0.1/8"), ("st-a0", "10.62.10.11/24"), ("lo", "::1/128"), ("st-a0", "fd00:4962:10::11/64"),
        ("st-a0", "fd00:4962:10::99/64")]
report(got == want and seen == [["ip", "-n", "startup-a", "-4", "-j", "addr", "show"],
                                ["ip", "-n", "startup-a", "-6", "-j", "addr", "show"]],
       "M10a live.read_addresses: IPv4 read as before; IPv6 read with -6, fe80:: skipped, ::1 kept, tentative listed, "
       "text form canonical", f"{got}; commands: {[' '.join(a) for a in seen]}")

# VERIFY's DAD wait (c4/verify.py check_dad), with "ip -6 -j addr show" and the clock mocked: live, CHECK and RENDER
# take longer than DAD (about 2 s, M10a step 0), so on the real network the wait finds nothing tentative.
import json as _json                # noqa: E402
import tempfile                     # noqa: E402
import types                        # noqa: E402
import verify as V                  # noqa: E402

def dad_run(states, wait=10):
    """states: one list of addr_info flags per poll, for one address on startup-a/st-a0. Returns (result, polls)."""
    polls = []
    clock = [0.0]
    def fake_run(argv, capture_output, text):
        flags = states[min(len(polls) // 2, len(states) - 1)]       # 2 namespaces read per poll
        polls.append(argv)
        info = dict({"family": "inet6", "local": "fd00:4962:10::11", "prefixlen": 64, "scope": "global"}, **flags)
        out = [{"ifname": "st-a0", "addr_info": [info]}] if argv[2] == "startup-a" else []
        return types.SimpleNamespace(returncode=0, stdout=_json.dumps(out), stderr="")
    real = (V.subprocess.run, V.time.sleep, V.time.monotonic, K.DAD_WAIT_SECONDS)
    V.subprocess.run = fake_run
    V.time.sleep = lambda s: clock.__setitem__(0, clock[0] + s)
    V.time.monotonic = lambda: clock[0]
    K.DAD_WAIT_SECONDS = wait
    try:
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "desired-state.json"), "w") as f:
                _json.dump({"namespaces": ["startup-a", "startup-b"]}, f)
            return V.check_dad(d), len(polls)
    finally:
        V.subprocess.run, V.time.sleep, V.time.monotonic, K.DAD_WAIT_SECONDS = real

r, n = dad_run([{"tentative": True}] * 4 + [{}])
report(r[0] == "PASS" and "waited 2.0 s" in r[1] and n == 10, "M10a VERIFY DAD: tentative for 2 s, then done = PASS",
       f"{r}; {n} reads (5 polls x 2 namespaces)")
r, n = dad_run([{"tentative": True}], wait=3)
report(r[0] == "FAIL" and "not finished after 3 s" in r[1] and "startup-a/st-a0 fd00:4962:10::11/64" in r[1],
       "M10a VERIFY DAD: still tentative at the timeout = FAIL naming the address", f"{r}")
r, n = dad_run([{"tentative": True, "dadfailed": True}])
report(r[0] == "FAIL" and "DAD failed" in r[1] and n == 2, "M10a VERIFY DAD: dadfailed = FAIL at once (no wait)",
       f"{r}; {n} reads")

# 9. live.py: nft JSON is compared without metainfo and handles.
raw = [{"metainfo": {"version": "1.0.9"}}] + [
    {k: dict(body, handle=i + 1)} for i, o in enumerate(BASE[2]["vtep-a"]) for k, body in o.items()]
report(L._strip_nft(raw) == BASE[2]["vtep-a"], "nft JSON: metainfo and handles stripped",
       f"{len(raw)} objects in, {len(L._strip_nft(raw))} out")

# 10. live.py refuses every command that is not on the read-only list.
reads = [["ip", "netns", "list"], ["ip", "-n", "vtep-a", "-d", "-j", "link", "show"],
         ["ip", "-n", "r1", "-4", "-j", "addr", "show"], ["ip", "-n", "r1", "-6", "-j", "addr", "show"],
         ["ip", "-n", "r1", "-j", "route", "show"],
         ["ip", "netns", "exec", "vtep-a", "nft", "-j", "list", "tables"],
         ["ip", "netns", "exec", "vtep-a", "nft", "-j", "-s", "list", "table", "inet", "c3_underlay"],
         ["ip", "netns", "exec", "iot-a", "ethtool", "-k", "iot-a0"],
         ["ip", "netns", "exec", "r1", "sysctl", "-n", "net.ipv4.ip_forward"],
         ["ovs-appctl", "-t", "ovs-vswitchd", "version"], ["ovs-vsctl", "--timeout=2", "list-br"],
         ["ovs-vsctl", "--timeout=2", "get-fail-mode", "ovs-iot"],
         ["ovs-vsctl", "--timeout=2", "get", "bridge", "ovs-iot", "datapath_type"],
         ["ovs-ofctl", "-O", "OpenFlow13", "diff-flows", "ovs-iot", "c4/build/ovs-iot.flows"]]
writes = [["ip", "-n", "vtep-a", "route", "replace", "10.62.255.2/32", "via", "10.62.0.10"],
          ["ip", "-n", "vtep-a", "link", "set", "vx-st", "down"], ["ip", "netns", "add", "x"],
          ["ip", "-n", "vtep-a", "addr", "add", "10.0.0.1/24", "dev", "lo"],
          ["ip", "-n", "startup-a", "-6", "addr", "add", "fd00:4962:10::99/64", "dev", "st-a0"],
          ["ip", "-n", "startup-a", "-6", "addr", "del", "fd00:4962:10::11/64", "dev", "st-a0"],
          ["ip", "netns", "exec", "vtep-a", "nft", "-f", "/tmp/x.nft"],
          ["ip", "netns", "exec", "vtep-a", "nft", "flush", "table", "inet", "c3_underlay"],
          ["ip", "netns", "exec", "iot-a", "ethtool", "-K", "iot-a0", "tx", "off"],
          ["ip", "netns", "exec", "r1", "sysctl", "-w", "net.ipv4.ip_forward=0"],
          ["ovs-vsctl", "--timeout=2", "set-fail-mode", "ovs-iot", "standalone"],
          ["ovs-vsctl", "--timeout=2", "del-br", "ovs-iot"],
          ["ovs-vsctl", "--timeout=2", "set", "bridge", "ovs-iot", "fail-mode=secure"],
          ["ovs-ofctl", "-O", "OpenFlow13", "add-flow", "ovs-iot", "priority=1,actions=drop"],
          ["ovs-ofctl", "-O", "OpenFlow13", "replace-flows", "ovs-iot", "f"],
          ["ovs-appctl", "-t", "ovs-vswitchd", "exit"], ["sh", "-c", "true"]]
bad_reads = [r for r in reads if not L.is_read_only(r)]
bad_writes = [w for w in writes if L.is_read_only(w)]
report(not bad_reads and not bad_writes, "read-only list",
       f"{len(reads)} reads accepted, {len(writes)} writes refused" if not bad_reads and not bad_writes
       else f"reads refused: {bad_reads}; writes accepted: {bad_writes}")
try:
    L.run_read(["ovs-vsctl", "--timeout=2", "set-fail-mode", "ovs-iot", "standalone"])
    report(False, "run_read refuses a write", "it ran")
except L.LiveError as e:
    report(True, "run_read refuses a write", str(e))

print()
print(f"SUMMARY: PASS {RESULTS['PASS']} / FAIL {RESULTS['FAIL']}")
sys.exit(0 if RESULTS["FAIL"] == 0 else 1)

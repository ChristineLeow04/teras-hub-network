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
import re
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

# 9. M3: exactly one OVS bridge, for the restricted tenant.
d = copy.deepcopy(BASE)
d["ovs"]["bridge"].append({"name": "ovs-st", "tenant": "startup", "fail-mode": "secure"})
expect_refused("two OVS bridges", d, "exactly 1 OVS bridge is supported")
d = copy.deepcopy(BASE)
d["ovs"]["bridge"][0]["tenant"] = "startup"
expect_refused("OVS bridge for another tenant", d, "exactly 1 OVS bridge is supported")

# 10. M3: ovs-iot.flows follows C3's two branches and the TCP ports.
flows = render.render_flows(BASE)
report(flows[-3:] == ["table=1,priority=90,ct_state=+trk+new,tcp,tp_dst=554,actions=ct(commit),NORMAL",
                      "table=1,priority=90,ct_state=+trk+new,tcp6,tp_dst=554,actions=ct(commit),NORMAL",
                      "table=1,priority=0,actions=drop"] and len(flows) == 15,
       "flows, stateful, port 554", f"{len(flows)} flows, last three {flows[-3:]}")
d = copy.deepcopy(BASE)
d["access-policy"]["stateful"] = False
d["access-policy"]["restricted-tenant"][0]["allow"].append({"name": "telnet", "protocol": "tcp", "port": 23})
flows = render.render_flows(d)
want = ["priority=300,arp,actions=NORMAL", "priority=300,icmp,actions=NORMAL", "priority=300,icmp6,actions=NORMAL",
        "priority=300,tcp,tp_dst=23,actions=NORMAL", "priority=300,tcp,tp_src=23,actions=NORMAL",
        "priority=300,tcp6,tp_dst=23,actions=NORMAL", "priority=300,tcp6,tp_src=23,actions=NORMAL",
        "priority=300,tcp,tp_dst=554,actions=NORMAL", "priority=300,tcp,tp_src=554,actions=NORMAL",
        "priority=300,tcp6,tp_dst=554,actions=NORMAL", "priority=300,tcp6,tp_src=554,actions=NORMAL",
        "priority=0,actions=drop"]
report(flows == want, "flows, stateless, ports 23 554", f"{flows}")

# 11. M3: nft comparison file: peer from accept-vxlan-from, VNIs sorted, C3's comments. ADR-011 stage 1: between
#     them, C3's "meta nfproto ipv6" rule (the intent has no VTEP IPv6 addresses, so all VXLAN over IPv6 is dropped).
nft = render.render_nft(BASE)
rules = [o["rule"] for o in nft["vtep-a"]["nftables"] if "rule" in o]
peer = rules[0]["expr"][1]["match"]["right"]
v6off = rules[1]["expr"][1]
vnis = rules[2]["expr"][1]["match"]["right"]
report(peer == "10.62.255.2" and vnis == {"set": [1001, 1002, 1003]}
       and v6off == {"match": {"op": "==", "left": {"meta": {"key": "nfproto"}}, "right": "ipv6"}}
       and [r["comment"] for r in rules] == ["c3: VXLAN from unknown VTEP", "c3: VXLAN over IPv6 not in use",
                                          "c3: unknown VNI"],
       "nft vtep-a: peer 10.62.255.2, VXLAN over IPv6 dropped, VNIs 1001-1003",
       f"peer {peer}, v6 rule {v6off}, vnis {vnis}")
d = copy.deepcopy(BASE)
d["access-policy"]["allowed-vni"] = [1001]
one = [o["rule"] for o in render.render_nft(d)["vtep-a"]["nftables"] if "rule" in o][2]["expr"][1]["match"]["right"]
report(one == 1001, "nft, one allowed VNI: a plain value, not a set (as nft -j lists it; probe_nft_single_vni.sh)",
       f"{one}")
# A VTEP with IPv6 (M10b, not built): RENDER must refuse, not keep the "VXLAN over IPv6 not in use" rule silently.
d = copy.deepcopy(BASE)
d["underlay"]["vtep"][0]["ipv6-address"] = "fd00:4962:ff::1"
expect_refused("VTEP with IPv6 (M10b not rendered yet)", d, "VTEP IPv6 yet (M10b)")


def yang_statements(body):
    """Top-level statements of a YANG block as (words before { or ;, sub-block text or None). Quoted strings and
    comments must already be blanked (yang_vtep), so braces inside them do not count."""
    out, start, depth, head, sub = [], 0, 0, None, 0
    for i, ch in enumerate(body):
        if ch == "{":
            if depth == 0:
                head, sub = body[start:i].split(), i + 1
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                out.append((head, body[sub:i]))
                start = i + 1
        elif ch == ";" and depth == 0:
            out.append((body[start:i].split(), None))
            start = i + 1
    return out


def yang_vtep(text):
    """({leaf kind and name under module/container underlay/list vtep}, type of leaf address) from the YANG text."""
    text = re.sub(r'"(?:\\.|[^"\\])*"|\'[^\']*\'|//[^\n]*|/\*.*?\*/', '""', text, flags=re.S)

    def child(stmts, kind, name):
        return next(b for h, b in stmts if h[:2] == [kind, name])
    module = next(b for h, b in yang_statements(text) if h[:1] == ["module"])
    vtep = yang_statements(child(yang_statements(child(yang_statements(module), "container", "underlay")),
                                 "list", "vtep"))
    nodes = {f"{h[0]} {h[1]}" for h, _b in vtep
             if h[0] in ("leaf", "leaf-list", "list", "container", "choice", "uses", "anydata", "anyxml")}
    address_type = [h[1] for h, _b in yang_statements(child(vtep, "leaf", "address")) if h[:1] == ["type"]]
    return nodes, address_type


# 11b. M10b tripwire (ADR-011 stage 1): the guard in render._vteps() checks VTEP_ADDRESS_FIELDS by exact name, so the
#     VTEP list in the YANG must still be exactly these leaves, with address an IPv4 type. Any change fails here.
#     The same parser must notice an added leaf (a copy of the YANG with "leaf ipv6-address" in list vtep).
WANT_VTEP = ({"leaf name", "leaf address", "leaf-list accept-vxlan-from"}, ["group-ipv4"])
yang_text = open(os.path.join(REPO, "c1", "yang", "teras-hub-intent.yang"), encoding="utf-8").read()
try:
    got_vtep = yang_vtep(yang_text)
except StopIteration:                 # module, container underlay, list vtep or leaf address not found
    got_vtep = (set(), [])
mutated = yang_text.replace("    list vtep {\n", "    list vtep {\n      leaf ipv6-address { type group-ipv6; }\n", 1)
try:
    mutant_seen = mutated != yang_text and yang_vtep(mutated) != WANT_VTEP
except StopIteration:
    mutant_seen = False
report(got_vtep == WANT_VTEP and mutant_seen, "YANG underlay/vtep leaves: name, address (group-ipv4), accept-vxlan-from",
       f"{sorted(got_vtep[0])}, address type {got_vtep[1]}; an added leaf is detected: {mutant_seen}"
       if got_vtep == WANT_VTEP and mutant_seen else
       f"VTEP leaves changed: update render._vteps() / VTEP_ADDRESS_FIELDS for IPv6 (M10b). Found {sorted(got_vtep[0])}, "
       f"address type {got_vtep[1]} (parser self-check on an added leaf: {mutant_seen})")

# 12. M3: desired state: the restricted tenant's ports have no kernel master under openflow; others do.
ds = render.render_desired_state(BASE)
links = {(x["ns"], x["name"]): x for x in ds["links"]}
ok = (links[("vtep-a", "va-iot0")]["master"] is None and links[("vtep-a", "vx-iot")]["master"] is None
      and links[("vtep-a", "va-st0")]["master"] == "br-st"
      and links[("vtep-b", "vx-rs")]["vxlan"] == {"id": 1002, "local": "10.62.255.2", "remote": "10.62.255.1",
                                                  "port": 4789})
report(ok, "desired state: masters and VXLAN", f"va-iot0 {links[('vtep-a', 'va-iot0')]['master']}, "
       f"va-st0 {links[('vtep-a', 'va-st0')]['master']}, vtep-b vx-rs {links[('vtep-b', 'vx-rs')]['vxlan']}")
report(len(ds["namespaces"]) == 10 and ds["c3"]["ovs"][1]["ports"] == ["vb-iot0", "vx-iot"],
       "desired state: 10 namespaces, vtep-b ovs-iot ports", f"{ds['namespaces']}, {ds['c3']['ovs'][1]['ports']}")

print()
print(f"SUMMARY: PASS {RESULTS['PASS']} / FAIL {RESULTS['FAIL']}")
sys.exit(0 if RESULTS["FAIL"] == 0 else 1)

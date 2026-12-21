#!/usr/bin/env python3
"""C4 stage 3, PLAN: compare what RENDER wrote in c4/build/ with the live network. READ-ONLY.

Usage (inside the network container teras-c4, from the repo root; c4/run.sh plan runs CHECK and RENDER first):
    python3 c4/plan.py [BUILD_DIR] [--show-commands]
        BUILD_DIR        folder RENDER wrote (default c4/build); plan.json is written there
        --show-commands  also print every read-only command that ran

What it does (c4/DESIGN.md section 5):
    1. Takes the pipeline lock (c4/lock.py: flock on c4/build/.pipeline.lock), waiting up to 10 s, else exit 2;
       when started by c4/run.sh (C4_LOCK_HELD=1) the lock is already held for the whole stage.
    2. Reads the live state with c4/live.py (read-only commands only).
    3. Compares (compare() below, no network access): "+ create", "~ update", "- delete" (only objects owned
       by name: VTEP /32 routes, addresses on the interfaces the intent names; C3-area extra flows, extra nft rules
       in chain input and the leftover netdev c3_iot table, which C3's apply.sh removes), and "! unexpected"
       (reported, never deleted).
    4. Gives every C2-area change its exact write commands (argv lists, DaoPhang's M4 answer 1) and a step of the
       write order (constants.APPLY_STEPS); C3-area changes have no command of their own: they are covered by ONE
       call of C3's script after the C2 commands (design 6.3). APPLY runs exactly these commands and derives nothing.
    4b. Curveball (ADR-012): compare_api() compares RENDER's api-settings.json with the running API's settings file
       (c4/build/api/settings.json); a difference is "+ create" or "~ update api-settings" with one command,
       "install -D ...", in the last write step (constants.APPLY_STEPS "api-settings"). DRIFT and VERIFY's PLAN see it too.
    5. Prints the plan (each action with its commands under it, "$ ..."), then every refusal reason. Writes
       BUILD_DIR/plan.json only when nothing is refused (a refused plan removes an old plan.json, so it can never be
       applied). plan.json "writes" = the commands in write order; "c3_call" = C3's script, or null.

Exit codes (c4/run.sh): 0 = no changes and nothing unexpected; 3 = changes pending or unexpected objects;
1 = refused (every reason printed); 2 = could not run (missing build file, lock busy, a read failed, a crash).
"""
import hashlib
import json
import os
import shlex
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)

import constants as K                  # noqa: E402
import live as L                       # noqa: E402
import lock as LK                      # noqa: E402

C3_POLICY_ENV = os.path.join("c3", "policy.env")
OPS = {"create": ("+", "create"), "update": ("~", "update"), "delete": ("-", "delete"),
       "unexpected": ("!", "unexpected")}


class Plan:
    def __init__(self):
        self.actions = []        # dicts: op, kind, key, detail, area ("C2" or "C3"), commands, step
        self.refusals = []       # strings, every reason (design N11)
        self.unchanged = 0
        self.c3_call = None      # {"env": {...}, "argv": [...]}: the one call of C3's script, or None

    def add(self, op, kind, key, detail="", area="C2", commands=None, step=None):
        """commands: the exact write commands (argv lists) for a C2-area change, run in step order by APPLY.
        C3-area changes and unexpected objects have none (C3's script covers the first; the second is never touched)."""
        self.actions.append({"op": op, "kind": kind, "key": key, "detail": detail, "area": area,
                             "commands": commands or [], "step": step})

    def ok(self, n=1):
        self.unchanged += n

    def refuse(self, reason):
        if reason not in self.refusals:
            self.refusals.append(reason)

    def changes(self):
        return [a for a in self.actions if a["op"] != "unexpected"]

    def unexpected(self):
        return [a for a in self.actions if a["op"] == "unexpected"]


# ---------------------------------------------------------------------------------------------------
# compare(): pure, no network. Inputs are what plan.py loads from BUILD_DIR, plus live.read_live()'s dict.
# ---------------------------------------------------------------------------------------------------

def _route_text(r):
    return f"{r['dst']} via {r['gateway']}" + ("" if r["metric"] is None else f" metric {r['metric']}")


# The write commands (design 6.2: the same commands as C2's scripts, c2/setup_underlay.sh, c2/setup_overlays.sh).
def _ip(ns, *args):
    return ["ip", "-n", ns] + [str(a) for a in args]


def _route_args(r):
    return [r["dst"], "via", r["gateway"]] + ([] if r["metric"] is None else ["metric", str(r["metric"])])


def _vxlan_create(x):
    """ip link add ... type vxlan, then MTU and master (a Linux bridge only: an OVS port such as vx-iot has no master
    in desired-state.json, C3's script adds it to ovs-iot, N12), then up (c2/setup_overlays.sh:63-79)."""
    ns, name, vx = x["ns"], x["name"], x["vxlan"]
    cmds = [_ip(ns, "link", "add", name, "type", "vxlan", "id", vx["id"], "local", vx["local"],
                "remote", vx["remote"], "dstport", vx["port"])]
    attrs = (["mtu", str(x["mtu"])] if x["mtu"] is not None else []) + (["master", x["master"]] if x["master"] else [])
    if attrs:
        cmds.append(_ip(ns, "link", "set", name, *attrs))
    cmds.append(_ip(ns, "link", "set", name, "up"))
    return cmds


def compare_refusals(plan, desired, apply_env, live):
    """Changes the pipeline will not make (design 5.1 step 4, render-mapping section 6)."""
    impl = apply_env.get("IMPLEMENTATION", "openflow")
    if impl != "openflow":
        plan.refuse(f"implementation {impl} not supported: only openflow (C3 Way 2) is supported until the "
                    f"lecturer answers (design Q7)")
    v = desired["c3"]["values"]
    c3 = "not supported by C3's apply.sh; needs a C3 change"
    if v["vxlan_dstport"] != K.C3_VXLAN_DSTPORT:
        plan.refuse(f"{c3}: underlay vxlan-dstport is {v['vxlan_dstport']}, C3 hard-codes {K.C3_VXLAN_DSTPORT} "
                    f"(c3/way1-nftables/apply.sh:19,33,37)")
    if v["ovs_bridge"] != K.C3_OVS_BRIDGE:
        plan.refuse(f"{c3}: OVS bridge name is {v['ovs_bridge']}, C3 hard-codes {K.C3_OVS_BRIDGE} "
                    f"(c3/way2-openflow/apply.sh:78-90)")
    if v["iot_vxlan_interface"] != K.C3_IOT_VXLAN:
        plan.refuse(f"{c3}: the restricted tenant's vxlan-interface is {v['iot_vxlan_interface']}, C3 hard-codes "
                    f"{K.C3_IOT_VXLAN} (c3/way2-openflow/apply.sh:80)")
    for h in v["iot_hosts"]:
        want_name = K.C3_IOT_HOSTS.get(h["vtep"])
        if h["name"] != want_name:
            plan.refuse(f"{c3}: the restricted tenant's host on {h['vtep']} is {h['name']}, C3 hard-codes "
                        f"{want_name} (c3/way2-openflow/apply.sh:88)")
        want_if = K.C3_IOT_HOST_INTERFACE.format(host=h["name"])
        if h["interface"] != want_if:
            plan.refuse(f"{c3}: host {h['name']}'s interface is {h['interface']}, C3 uses {want_if} "
                        f"(c3/way2-openflow/apply.sh:89)")
    for ns in desired["namespaces"]:
        if ns not in live["namespaces"]:
            plan.refuse(f"needs rebuild: namespace {ns} is in the intent but not in the network (design Q3)")


def compare_links(plan, desired, live):
    ovs_ports = {(o["vtep"], p) for o in desired["c3"]["ovs"] for p in o["ports"]}
    allowed = {(o["vtep"], d) for o in desired["c3"]["ovs"] for d in o["devices"]}
    wanted = {(x["ns"], x["name"]) for x in desired["links"]}
    for x in desired["links"]:
        ns, name = x["ns"], x["name"]
        if ns not in live["namespaces"]:
            continue                                     # refused already (needs rebuild)
        have = live["links"][ns].get(name)
        where = f"{ns}/{name}"
        if have is None:
            if x["kind"] == "bridge":
                cmds = [_ip(ns, "link", "add", name, "type", "bridge")]
                if x["mtu"] is not None:
                    cmds.append(_ip(ns, "link", "set", name, "mtu", x["mtu"]))
                cmds.append(_ip(ns, "link", "set", name, "up"))           # c2/setup_overlays.sh:47-52
                plan.add("create", "bridge", where, commands=cmds, step=K.APPLY_STEPS["bridge"])
            elif x["kind"] == "vxlan":
                vx = x["vxlan"]
                plan.add("create", "vxlan", where, f"id {vx['id']} local {vx['local']} remote {vx['remote']} "
                                                   f"dstport {vx['port']} mtu {x['mtu']}",
                         commands=_vxlan_create(x), step=K.APPLY_STEPS["vxlan"])
            else:
                plan.refuse(f"needs rebuild: {x['kind']} interface {name} in namespace {ns} is in the intent "
                            f"but not in the network (design Q3)")
            continue
        if have["kind"] != x["kind"]:
            plan.refuse(f"needs rebuild: {where} is a {have['kind']} in the network, the intent has a {x['kind']}")
            continue
        same = True
        if x["vxlan"] is not None and have["vxlan"] != x["vxlan"]:
            diffs = [f"{k} {have['vxlan'].get(k)} -> {x['vxlan'][k]}" for k in ("id", "local", "remote", "port")
                     if have["vxlan"].get(k) != x["vxlan"][k]]
            plan.add("update", "vxlan", where, ", ".join(diffs) + " (delete and re-create)",
                     commands=[_ip(ns, "link", "del", name)] + _vxlan_create(x), step=K.APPLY_STEPS["vxlan"])
            same = False
        if x["mtu"] is not None and have["mtu"] != x["mtu"]:
            plan.add("update", "link", where, f"mtu {have['mtu']} -> {x['mtu']}",
                     commands=[_ip(ns, "link", "set", name, "mtu", x["mtu"])], step=K.APPLY_STEPS["link"])
            same = False
        if have["master"] != x["master"]:
            detail = f"master {have['master'] or 'none'} -> {x['master'] or 'none'}"
            if (ns, name) in ovs_ports:                           # C3's apply.sh does "nomaster" for its ports
                plan.add("update", "link", where, detail, "C3")
            else:
                cmd = ["master", x["master"]] if x["master"] else ["nomaster"]
                plan.add("update", "link", where, detail, commands=[_ip(ns, "link", "set", name, *cmd)],
                         step=K.APPLY_STEPS["link"])
            same = False
        if not have["up"]:
            plan.add("update", "link", where, "down -> up", commands=[_ip(ns, "link", "set", name, "up")],
                     step=K.APPLY_STEPS["link"])
            same = False
        if same:
            plan.ok()
    for ns in live["namespaces"]:
        if ns not in desired["namespaces"]:
            plan.add("unexpected", "namespace", ns, "(not managed; not deleted)")
            continue
        for name, have in sorted(live["links"][ns].items()):
            if (ns, name) not in wanted and (ns, name) not in allowed:
                plan.add("unexpected", have["kind"], f"{ns}/{name}", "(not managed; not deleted)")
    refuse_renames(plan, desired, live, wanted | allowed)


def refuse_renames(plan, desired, live, known):
    """A planned create whose identity matches an unexpected device looks like a rename (DaoPhang's M3 answer 3):
    APPLY would fail creating it (a VXLAN with the same VNI clashes with the old one), so PLAN refuses.
    Identity: VXLAN = its VNI; bridge = its member ports (the same non-empty set of interfaces)."""
    for x in desired["links"]:
        ns, name = x["ns"], x["name"]
        if ns not in live["namespaces"] or name in live["links"][ns] or x["kind"] not in ("vxlan", "bridge"):
            continue                                     # not a planned create
        members = {y["name"] for y in desired["links"] if y["ns"] == ns and y["master"] == name}
        for old, have in sorted(live["links"][ns].items()):
            if (ns, old) in known or have["kind"] != x["kind"]:
                continue
            if x["kind"] == "vxlan":
                same = have["vxlan"] is not None and have["vxlan"].get("id") == x["vxlan"]["id"]
                why = f"same VNI {x['vxlan']['id']}"
            else:
                old_members = {n for n, d in live["links"][ns].items() if d["master"] == old}
                same = bool(members) and old_members == members
                why = "same member ports " + ", ".join(sorted(members))
            if same:
                plan.refuse(f"{x['kind']} {ns}/{name} looks like a rename of {old}: needs rebuild ({why}; design Q3)")


def compare_addresses(plan, desired, live):
    """C4 owns the addresses on the interfaces the intent names (DaoPhang's M3 answer 2, design N5): an extra
    address there is "- delete". On lo, C4 owns the two addresses RENDER puts in desired-state.json (127.0.0.1/8, and
    the VTEP /32 that C2 puts on lo, c2/setup_underlay.sh:54-55; M10a: also ::1/128): missing = "+ create". Any other
    address on lo, or on an interface not in the intent, stays "! unexpected".
    M10a: IPv6 addresses follow the same rules. Both sides are in c4/ipv6.py's text form (RENDER and live.py), and
    live.py skips link-local (fe80::) addresses. Each address is its own (namespace, interface, address) key, so an
    IPv6 create or delete never touches an IPv4 address, and no address action writes a route."""
    want = {(a["ns"], a["dev"], a["address"]) for a in desired["addresses"]}
    owned = {(x["ns"], x["name"]) for x in desired["links"] if x["kind"] != "loopback"}
    for ns, dev, addr in sorted(want):
        if ns not in live["namespaces"]:
            continue
        if (dev, addr) in live["addresses"][ns]:
            plan.ok()
        else:
            plan.add("create", "address", f"{ns}/{dev}", addr, commands=[_ip(ns, "addr", "replace", addr, "dev", dev)],
                     step=K.APPLY_STEPS["address-create"])
    for ns in desired["namespaces"]:
        for dev, addr in sorted(live["addresses"].get(ns, [])):
            if (ns, dev, addr) in want:
                continue
            if (ns, dev) in owned:
                plan.add("delete", "address", f"{ns}/{dev}", addr, commands=[_ip(ns, "addr", "del", addr, "dev", dev)],
                         step=K.APPLY_STEPS["address-delete"])
            else:
                plan.add("unexpected", "address", f"{ns}/{dev}", f"{addr} (not managed; not deleted)")


def compare_routes(plan, desired, routes, live):
    """Routes to a VTEP /32 in the VTEP and router namespaces are owned (design N5): missing ones are created,
    extra ones deleted, and a metric change on the same gateway is one "~ update" (design Q6)."""
    vtep_dsts = {f"{o}/{K.VTEP_PREFIX_LEN}" for o in
                 {x["vxlan"]["local"] for x in desired["links"] if x["vxlan"]}}
    owner_ns = sorted({x["ns"] for x in desired["links"] if x["vxlan"]} | {s["ns"] for s in desired["sysctls"]})
    for ns in owner_ns:
        if ns not in live["namespaces"]:
            continue
        have = [r for r in live["routes"][ns] if r["dst"] in vtep_dsts]
        others = [r for r in live["routes"][ns] if r["dst"] not in vtep_dsts and r["protocol"] != "kernel"]
        for dst in sorted({r[1] for r in routes if r[0] == ns} | {r["dst"] for r in have}):
            w = [{"dst": dst, "gateway": gw, "metric": m} for n, d, gw, m in routes if n == ns and d == dst]
            h = [{"dst": dst, "gateway": r["gateway"], "metric": r["metric"]} for r in have if r["dst"] == dst]
            for r in list(w):                            # exact matches
                if r in h:
                    w.remove(r)
                    h.remove(r)
                    plan.ok()
            updates = []                                 # same gateway, other metric: one update (design Q6)
            for r in list(w):
                same_gw = [x for x in h if x["gateway"] == r["gateway"]]
                if same_gw:
                    old = same_gw[0]
                    h.remove(old)
                    w.remove(r)
                    updates.append((old, r))
            # "route replace" keys on destination and metric, not on the gateway (probe_route_replace.sh A, C): a
            # replace of metric M replaces whatever route this destination has with metric M. So a live route whose
            # metric one of the replaces below writes is already gone by the time a "route del" would run (it would
            # fail: no such route). Such a route gets no del command; every other old route is deleted.
            put = {r["metric"] for r in w} | {r["metric"] for _old, r in updates}
            def replaced(m):
                return (f"the route replace {'with no metric' if m is None else f'of metric {m}'} replaces it "
                        f"(same destination and metric)")
            for old, r in updates:
                cmds = [_ip(ns, "route", "replace", *_route_args(r))]               # new first (design Q6)
                detail = f"metric {old['metric']} -> {r['metric']}"
                if old["metric"] in put:
                    detail += " (no route del: " + replaced(old["metric"]) + ")"
                else:
                    cmds.append(_ip(ns, "route", "del", *_route_args(old)))       # then the old one
                plan.add("update", "route", f"{ns} {dst} via {r['gateway']}", detail, commands=cmds,
                         step=K.APPLY_STEPS["route-update"])
            for r in w:
                plan.add("create", "route", f"{ns} {_route_text(r)}",
                         commands=[_ip(ns, "route", "replace", *_route_args(r))], step=K.APPLY_STEPS["route-create"])
            for r in h:
                if r["metric"] in put:
                    plan.add("delete", "route", f"{ns} {_route_text(r)}",
                             "(no route del: " + replaced(r["metric"]) + ")",
                             step=K.APPLY_STEPS["route-delete"])
                else:
                    plan.add("delete", "route", f"{ns} {_route_text(r)}",
                             commands=[_ip(ns, "route", "del", *_route_args(r))], step=K.APPLY_STEPS["route-delete"])
        for r in others:
            plan.add("unexpected", "route", f"{ns} {_route_text(r)}", "(not managed; not deleted)")
    for ns in desired["namespaces"]:
        if ns in owner_ns or ns not in live["namespaces"]:
            continue
        for r in live["routes"][ns]:
            if r["protocol"] != "kernel":
                plan.add("unexpected", "route", f"{ns} {_route_text(r)}", "(not managed; not deleted)")


def compare_sysctls(plan, desired, live):
    for s in desired["sysctls"]:
        if s["ns"] not in live["namespaces"]:
            continue
        have = live["sysctls"].get((s["ns"], s["key"]))
        if have == s["value"]:
            plan.ok()
        else:
            plan.add("update", "sysctl", f"{s['ns']} {s['key']}", f"{have} -> {s['value']}",
                     commands=[["ip", "netns", "exec", s["ns"], "sysctl", "-qw", f"{s['key']}={s['value']}"]],
                     step=K.APPLY_STEPS["sysctl"])                 # c2/setup_underlay.sh:50-51


def _nft_rule_label(rule):
    return f"\"{rule['comment']}\"" if rule.get("comment") else json.dumps(rule.get("expr"), sort_keys=True)


def _pair_rules(missing, extra):
    """[(missing rule or None, extra rule or None)]: a changed rule shows as one create and one delete, printed next
    to each other (DaoPhang's M3 answer 4). Rules with the same comment are paired first, then the rest in order."""
    extra_left = list(extra)
    pairs, unpaired = [], []
    for r in missing:
        e = next((x for x in extra_left if r.get("comment") and x.get("comment") == r.get("comment")), None)
        if e is None:
            unpaired.append(r)
        else:
            extra_left.remove(e)
            pairs.append((r, e))
    n = max(len(unpaired), len(extra_left))
    pairs += [(unpaired[i] if i < len(unpaired) else None, extra_left[i] if i < len(extra_left) else None)
              for i in range(n)]
    return pairs


def compare_nft(plan, vtep, want_objects, tables, live_objects):
    """The C3 area's nft state in one VTEP, against the comparison-only file (JSON, no handles)."""
    table_name = f"{K.NFT_UNDERLAY_FAMILY} {K.NFT_UNDERLAY_TABLE}"
    iot_name = f"{K.NFT_IOT_FAMILY} {K.NFT_IOT_TABLE}"
    for t in tables:
        if t == iot_name:
            plan.add("delete", "nft-table", f"{vtep}/{t}", "(Way 1 leftover; C3's apply.sh deletes it)", "C3")
        elif t != table_name:
            plan.add("unexpected", "nft-table", f"{vtep}/{t}", "(not managed; not deleted)")
    if live_objects is None:
        plan.add("create", "nft-table", f"{vtep}/{table_name}", "", "C3")
        return
    plan.ok()
    want_chains = {o["chain"]["name"]: o["chain"] for o in want_objects if "chain" in o}
    have_chains = {o["chain"]["name"]: o["chain"] for o in live_objects if "chain" in o}
    for name, chain in want_chains.items():
        where = f"{vtep}/{table_name}/{name}"
        if name not in have_chains:
            plan.add("create", "nft-chain", where, "", "C3")
            continue
        diffs = [f"{k} {have_chains[name].get(k)} -> {chain[k]}" for k in sorted(chain)
                 if have_chains[name].get(k) != chain[k]]
        if diffs:
            plan.add("update", "nft-chain", where, ", ".join(diffs), "C3")
        else:
            plan.ok()
        want_rules = [o["rule"] for o in want_objects if "rule" in o and o["rule"]["chain"] == name]
        have_rules = [o["rule"] for o in live_objects if "rule" in o and o["rule"]["chain"] == name]
        missing = [r for r in want_rules if r not in have_rules]
        extra = [r for r in have_rules if r not in want_rules]
        for r, e in _pair_rules(missing, extra):       # a changed rule: its create and delete side by side
            if r is not None:
                plan.add("create", "nft-rule", where, _nft_rule_label(r), "C3")
            if e is not None:
                plan.add("delete", "nft-rule", where, _nft_rule_label(e), "C3")
        if not missing and not extra:
            if have_rules == want_rules:
                plan.ok(len(want_rules))
            else:
                plan.add("update", "nft-chain", where, "rule order differs", "C3")
    for name in sorted(set(have_chains) - set(want_chains)):
        plan.add("unexpected", "nft-chain", f"{vtep}/{table_name}/{name}", "(not managed; not deleted)")
    for o in live_objects:
        kind = next(iter(o))
        if kind not in ("table", "chain", "rule"):
            plan.add("unexpected", f"nft-{kind}", f"{vtep}/{table_name}/{o[kind].get('name', '?')}",
                     "(not managed; not deleted)")


def compare_c3(plan, desired, nft_want, flow_count, live):
    c3 = desired["c3"]
    for o in c3["ovs"]:
        vtep, bridge = o["vtep"], o["bridge"]
        if vtep not in live["namespaces"]:
            continue
        s = live["ovs"][vtep]
        for daemon, up in (("ovsdb-server", s["ovsdb"]), ("ovs-vswitchd", s["vswitchd"])):
            if up:
                plan.ok()
            else:
                plan.add("create", "ovs-daemon", f"{vtep}/{daemon}", "(not running)", "C3")
        if s["bridges"] is not None:
            for extra in s["bridges"]:
                if extra != bridge:
                    plan.add("unexpected", "ovs-bridge", f"{vtep}/{extra}", "(not managed; not deleted)")
            if bridge not in s["bridges"]:
                plan.add("create", "ovs-bridge", f"{vtep}/{bridge}", f"fail-mode {o['fail_mode']}", "C3")
            else:
                where = f"{vtep}/{bridge}"
                checks = (("fail-mode", s["fail_mode"] or "(none)", o["fail_mode"]),
                          ("controller", " ".join(s["controller"]) or "none", o["controller"] or "none"),
                          ("datapath_type", s["datapath_type"] or "(none)", o["datapath_type"]))
                for what, have, want in checks:
                    if have == want:
                        plan.ok()
                    else:
                        plan.add("update", "ovs-bridge", where, f"{what} {have} -> {want}", "C3")
                for p in o["ports"]:
                    if p in s["ports"]:
                        plan.ok()
                    else:
                        plan.add("create", "ovs-port", f"{where}/{p}", "", "C3")
                for p in s["ports"]:
                    if p not in o["ports"]:
                        plan.add("unexpected", "ovs-port", f"{where}/{p}", "(not managed; not deleted)")
                if s["flow_diff"] is not None:
                    for sign, flow in s["flow_diff"]:      # probe 2: "-" = only in the switch, "+" = only in the file
                        plan.add("delete" if sign == "-" else "create", "flow", where, flow, "C3")
                    plan.ok(max(0, flow_count - sum(1 for sign, _f in s["flow_diff"] if sign == "+")))
                dev = live["links"][vtep].get(bridge)
                if dev is not None and dev["up"]:
                    plan.ok()
                else:
                    plan.add("update", "link", where, "down -> up" if dev else "missing (C3's apply.sh sets it up)",
                             "C3")
        tables, objects = live["nft"][vtep]
        compare_nft(plan, vtep, nft_want[vtep], tables, objects)
    for t in c3["tx_checksum_off"]:
        key = (t["ns"], t["dev"])
        if key not in live["tx_checksum"]:
            continue
        if live["tx_checksum"][key] == "off":
            plan.ok()
        else:
            plan.add("update", "tx-checksum", f"{t['ns']}/{t['dev']}", f"{live['tx_checksum'][key]} -> off", "C3")


def calls_c3(plan, desired):
    """Will APPLY have to call C3's apply.sh? Any C3-area change, or a re-created restricted VXLAN (N12)."""
    iot_vx = desired["c3"]["values"]["iot_vxlan_interface"]
    return any(a["area"] == "C3" or (a["kind"] == "vxlan" and a["key"].endswith("/" + iot_vx))
               for a in plan.changes())


def compare(desired, routes, nft_want, flow_count, apply_env, rendered_policy, c3_policy, live):
    plan = Plan()
    compare_refusals(plan, desired, apply_env, live)
    compare_links(plan, desired, live)
    compare_addresses(plan, desired, live)
    compare_routes(plan, desired, routes, live)
    compare_sysctls(plan, desired, live)
    compare_c3(plan, desired, nft_want, flow_count, live)
    if calls_c3(plan, desired) and not K.C3_POLICY_ENV_SUPPORTED and rendered_policy != c3_policy:
        diffs = [f"{k} (rendered {rendered_policy.get(k)!r}, c3/policy.env {c3_policy.get(k)!r})"
                 for k in K.POLICY_ENV_KEYS if rendered_policy.get(k) != c3_policy.get(k)]
        plan.refuse("policy change needs c3-policy-env-override.diff (C3): a C3-area change is needed, C3's "
                    "apply.sh reads only c3/policy.env, and it differs from the rendered policy.env in "
                    + "; ".join(diffs) + " (design N3)")
    if calls_c3(plan, desired):
        plan.c3_call = c3_call(plan, apply_env)
    plan.actions.sort(key=lambda a: (a["area"] != "C2", a["op"] == "unexpected"))   # C2 first; stable
    return plan


def compare_api(plan, want, live_raw, build=K.BUILD_DIR):
    """Curveball (ADR-012): the running API's settings file against RENDER's api-settings.json. Pure, no network.
    want: the rendered settings (dict). live_raw: the bytes of constants.API_SETTINGS_LIVE, or None if it is missing.
    The live file is compared as data (json), so whitespace alone is no change; a file that is not JSON is replaced.
    No clients wanted and no live file: nothing to do (an intent without api)."""
    key = K.API_SETTINGS_LIVE
    command = [["install", "-D", "-m", "0644", os.path.join(build, K.API_SETTINGS_RENDERED), key]]
    if live_raw is None:
        if want.get("client"):
            plan.add("create", "api-settings", key, f"token-lifetime {want.get('token-lifetime')} s, "
                     f"{len(want['client'])} client(s), {len(want.get('revoked-token', []))} revoked token(s)",
                     area="C4", commands=command, step=K.APPLY_STEPS["api-settings"])
        else:
            plan.ok()
        return
    try:
        live = json.loads(live_raw.decode("utf-8"))
    except ValueError:
        live = None
    if live == want:
        plan.ok()
        return
    if not isinstance(live, dict):
        detail = "the live file is not valid JSON"
    else:
        parts = []
        if live.get("token-lifetime") != want.get("token-lifetime"):
            parts.append(f"token-lifetime {live.get('token-lifetime')} -> {want.get('token-lifetime')}")
        if live.get("client") != want.get("client"):
            parts.append("clients " + ",".join(f"{c.get('name')}:{c.get('role')}" for c in live.get("client") or [])
                         + " -> " + ",".join(f"{c['name']}:{c['role']}" for c in want.get("client") or []))
        added = sorted(set(want.get("revoked-token", [])) - set(live.get("revoked-token") or []))
        removed = sorted(set(live.get("revoked-token") or []) - set(want.get("revoked-token", [])))
        if added:
            parts.append("revoke " + ",".join(added))
        if removed:
            parts.append("un-revoke " + ",".join(removed))
        detail = "; ".join(parts) or "other keys differ"
    plan.add("update", "api-settings", key, detail, area="C4", commands=command, step=K.APPLY_STEPS["api-settings"])


def read_api(build):
    """(rendered API settings, bytes of the live settings file or None). The rendered file must exist."""
    with open(os.path.join(build, K.API_SETTINGS_RENDERED), encoding="utf-8") as f:
        want = json.load(f)
    try:
        with open(os.path.join(REPO, K.API_SETTINGS_LIVE), "rb") as f:
            live_raw = f.read()
    except FileNotFoundError:
        live_raw = None
    return want, live_raw


def c3_call(plan, apply_env):
    """The one call of C3's script (design 6.3), with STATEFUL from apply.env. With C3_POLICY_ENV_SUPPORTED it also
    passes the rendered policy.env; without it, C3's script reads c3/policy.env, which compare() has checked equals
    the rendered values (else refused, N3; APPLY checks it again just before the call)."""
    if "STATEFUL" not in apply_env:
        plan.refuse("c4/build/apply.env has no STATEFUL value: C3's script needs it (design 6.3)")
        return None
    env = {"STATEFUL": apply_env["STATEFUL"]}
    if K.C3_POLICY_ENV_SUPPORTED:
        env["POLICY_ENV"] = os.path.join(REPO, K.BUILD_DIR, "policy.env")
    return {"env": env, "argv": ["sh", K.C3_APPLY_SCRIPT]}


def writes(plan):
    """The C2-area commands in write order (constants.APPLY_STEPS; stable within a step), as plan.json lists them."""
    c2 = [a for a in plan.changes() if a["commands"]]
    out = []
    for a in sorted(c2, key=lambda a: a["step"]):
        for argv in a["commands"]:
            out.append({"action": action_line(a), "argv": argv})
    return out


def command_text(argv, env=None):
    return " ".join([f"{k}={shlex.quote(v)}" for k, v in (env or {}).items()] + [shlex.quote(x) for x in argv])


def action_line(a):
    sym, word = OPS[a["op"]]
    return (f"{sym} {word} {a['kind']} {a['key']}" + (f"  {a['detail']}" if a["detail"] else "")
            + ("   [C3 area]" if a["area"] == "C3" else ""))


# ---------------------------------------------------------------------------------------------------
# Loading c4/build/, printing, plan.json
# ---------------------------------------------------------------------------------------------------

def read_env_values(path):
    """The values of C3's policy.env keys (and IMPLEMENTATION/STATEFUL) as the shell reads the file, in a
    clean environment (the same comparison as c4/tests/test_render.sh). Reads a local file only."""
    keys = list(K.POLICY_ENV_KEYS) + ["IMPLEMENTATION", "STATEFUL"]
    script = 'f=$1; shift; . "$f"; for k in "$@"; do eval "v=\\${$k-}"; printf "%s=%s\\n" "$k" "$v"; done'
    p = subprocess.run(["env", "-i", "PATH=/usr/sbin:/usr/bin:/sbin:/bin", "sh", "-c", script, "_", path] + keys,
                       capture_output=True, text=True)
    if p.returncode != 0:
        raise L.LiveError(f"cannot read {path}: {p.stderr.strip()}")
    values = dict(line.split("=", 1) for line in p.stdout.splitlines())
    return {k: v for k, v in values.items() if v != ""}


def load_build(build):
    def path(name):
        p = os.path.join(build, name)
        if not os.path.isfile(p):
            raise FileNotFoundError(f"{p} is missing: run RENDER first (sh c4/run.sh render)")
        return p
    desired = json.load(open(path("desired-state.json")))
    routes = []
    for line in open(path("routes")):
        parts = line.split()
        if not parts or parts[0].startswith("#"):
            continue
        routes.append((parts[0], parts[1], parts[3], int(parts[5]) if len(parts) > 5 else None))
    nft_want = {v: json.load(open(path(f)))["nftables"] for v, f in desired["c3"]["nft_files"].items()}
    flows = [line for line in open(path(desired["c3"]["flows_file"])) if line.strip()]
    apply_env = read_env_values(path("apply.env"))
    rendered = {k: v for k, v in read_env_values(path("policy.env")).items() if k in K.POLICY_ENV_KEYS}
    files = ["apply.env", "desired-state.json", desired["c3"]["flows_file"], "policy.env", "routes"] + \
        sorted(desired["c3"]["nft_files"].values())
    digests = {f: hashlib.sha256(open(path(f), "rb").read()).hexdigest() for f in files}
    return desired, routes, nft_want, len(flows), apply_env, rendered, digests


def print_plan(plan, intent, commit, build, label="PLAN"):
    if commit == "MISSING":              # not started through c4/pipeline.sh (DaoPhang's M3 answer 7)
        print(f"{label}  test build {build}/ (no COMMIT/INTENT from c4/pipeline.sh)")
    else:
        print(f"{label}  intent {intent} @ {commit}")
    for a in plan.actions:
        sym, word = OPS[a["op"]]
        tail = "   [C3 area]" if a["area"] == "C3" else ""
        print(f"  {sym} {word:<11} {a['kind']} {a['key']}" + (f"  {a['detail']}" if a["detail"] else "") + tail)
        for argv in a["commands"]:                       # the exact commands APPLY will run (M4 answer 1)
            print(f"      $ {command_text(argv)}")
    if plan.c3_call is not None:
        print("  C3 area: one call of C3's script, after every C2 command (design 6.3):")
        print(f"      $ {command_text(plan.c3_call['argv'], plan.c3_call['env'])}")
    print(f"  = {plan.unchanged} resources unchanged")
    counts = {op: sum(1 for a in plan.actions if a["op"] == op) for op in OPS}
    print(f"{label.capitalize()}: {counts['create']} to create, {counts['update']} to update, "      # Plan: / Drift:
          f"{counts['delete']} to delete, {counts['unexpected']} unexpected.")


def main(argv):
    """Take the pipeline lock (unless c4/run.sh already holds it for the whole stage), then plan under it."""
    lock = None
    if not LK.held():
        lock = LK.take()
        if lock is None:
            print(f"PLAN ERROR: {LK.BUSY}")
            return 2
    try:
        return plan_main(argv)
    finally:
        if lock is not None:
            lock.close()


def make_plan(build, show=False, label="PLAN"):
    """Load BUILD_DIR, read the live network (read-only), compare, print the plan and any refusals.
    Returns (rc, plan, record): rc is None when the plan can be applied (record = what plan.json holds), 1 when it is
    refused, 2 when it could not run. Used by PLAN, APPLY (c4/apply.py), VERIFY (c4/verify.py) and DRIFT (c4/drift.py,
    label="DRIFT": its two header lines say DRIFT instead of PLAN, and its counts line "Drift: ..."); writes nothing."""
    commit = os.environ.get("COMMIT") or "MISSING"
    intent = "(test build)" if commit == "MISSING" else os.environ.get("INTENT", K.DEFAULT_INTENT)
    print(f"-- {label}: {build}/ against the live network (read-only)")
    try:
        desired, routes, nft_want, flow_count, apply_env, rendered, digests = load_build(build)
        c3_policy = {k: v for k, v in read_env_values(C3_POLICY_ENV).items() if k in K.POLICY_ENV_KEYS}
        api_want, api_live = read_api(build)                 # curveball (ADR-012)
        digests[K.API_SETTINGS_RENDERED] = hashlib.sha256(
            open(os.path.join(build, K.API_SETTINGS_RENDERED), "rb").read()).hexdigest()
    except (OSError, ValueError, KeyError, L.LiveError) as e:
        print(f"PLAN ERROR: {e} (exit 2, could not run)")
        return 2, None, None
    try:
        live = L.read_live(desired, build)
    except L.LiveError as e:
        print(f"PLAN ERROR: {e} (exit 2, could not run)")
        return 2, None, None
    plan = compare(desired, routes, nft_want, flow_count, apply_env, rendered, c3_policy, live)
    compare_api(plan, api_want, api_live, build)            # curveball (ADR-012): after the network actions
    print_plan(plan, intent, commit, build, label)
    if show:
        print("Read-only commands run:")
        for c in L.COMMANDS_RUN:
            print(f"  $ {c}")
    if plan.refusals:
        print(f"PLAN REFUSED (exit 1): {len(plan.refusals)} reason(s). Nothing will be applied; no plan.json.")
        for r in plan.refusals:
            print(f"  - {r}")
        return 1, plan, None
    record = {"intent": intent, "commit": commit, "intent_clean": os.environ.get("INTENT_CLEAN") or "MISSING",
              "build_sha256": digests, "actions": plan.changes(), "unexpected": plan.unexpected(),
              "unchanged": plan.unchanged, "calls_c3_apply": plan.c3_call is not None,
              "writes": writes(plan), "c3_call": plan.c3_call}
    return None, plan, record


def plan_main(argv):
    show = "--show-commands" in argv
    args = [a for a in argv if a != "--show-commands"]
    if len(args) > 1:
        print("usage: python3 c4/plan.py [BUILD_DIR] [--show-commands]", file=sys.stderr)
        return 2
    build = args[0] if args else K.BUILD_DIR
    rc, plan, record = make_plan(build, show)
    plan_json = os.path.join(build, "plan.json")
    if rc is not None:
        if rc == 1 and os.path.exists(plan_json):       # a refused plan can never be applied
            os.remove(plan_json)
        return rc
    with open(plan_json, "w", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(record, indent=2, sort_keys=True) + "\n")
    print(f"wrote {plan_json}")
    if plan.actions:
        print(f"PLAN: changes pending or unexpected objects (exit 3).")
        return 3
    print("PLAN: no changes (exit 0).")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except Exception:                                   # a bug, not a refusal: report "could not run"
        import traceback
        traceback.print_exc()
        print("PLAN ERROR: unexpected failure (exit 2, could not run).")
        sys.exit(2)

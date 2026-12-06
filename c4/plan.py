#!/usr/bin/env python3
"""C4 stage 3, PLAN: compare what RENDER wrote in c4/build/ with the live network. READ-ONLY.

Usage (inside the network container teras-c4, from the repo root; c4/run.sh plan runs CHECK and RENDER first):
    python3 c4/plan.py [BUILD_DIR] [--show-commands]
        BUILD_DIR        folder RENDER wrote (default c4/build); plan.json is written there
        --show-commands  also print every read-only command that ran

What it does (c4/DESIGN.md section 5):
    1. Takes the pipeline lock (fcntl.flock on /run/c4-pipeline.lock), waiting up to 10 s, else exit 2.
    2. Reads the live state with c4/live.py (read-only commands only).
    3. Compares (compare() below, no network access): "+ create", "~ update", "- delete" (only objects owned
       by name: VTEP /32 routes, addresses on the interfaces the intent names; C3-area extra flows, extra nft rules
       in chain input and the leftover netdev c3_iot table, which C3's apply.sh removes), and "! unexpected"
       (reported, never deleted).
    4. Prints the plan, then every refusal reason. Writes BUILD_DIR/plan.json only when nothing is refused
       (a refused plan removes an old plan.json, so it can never be applied).

Exit codes (c4/run.sh): 0 = no changes and nothing unexpected; 3 = changes pending or unexpected objects;
1 = refused (every reason printed); 2 = could not run (missing build file, lock busy, a read failed, a crash).
"""
import fcntl
import hashlib
import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)

import constants as K                  # noqa: E402
import live as L                       # noqa: E402

C3_POLICY_ENV = os.path.join("c3", "policy.env")
OPS = {"create": ("+", "create"), "update": ("~", "update"), "delete": ("-", "delete"),
       "unexpected": ("!", "unexpected")}


class Plan:
    def __init__(self):
        self.actions = []        # dicts: op, kind, key, detail, area ("C2" or "C3")
        self.refusals = []       # strings, every reason (design N11)
        self.unchanged = 0

    def add(self, op, kind, key, detail="", area="C2"):
        self.actions.append({"op": op, "kind": kind, "key": key, "detail": detail, "area": area})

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
                    f"(c3/way1-nftables/apply.sh:23,26)")
    if v["ovs_bridge"] != K.C3_OVS_BRIDGE:
        plan.refuse(f"{c3}: OVS bridge name is {v['ovs_bridge']}, C3 hard-codes {K.C3_OVS_BRIDGE} "
                    f"(c3/way2-openflow/apply.sh:65-77)")
    if v["iot_vxlan_interface"] != K.C3_IOT_VXLAN:
        plan.refuse(f"{c3}: the restricted tenant's vxlan-interface is {v['iot_vxlan_interface']}, C3 hard-codes "
                    f"{K.C3_IOT_VXLAN} (c3/way2-openflow/apply.sh:67)")
    for h in v["iot_hosts"]:
        want_name = K.C3_IOT_HOSTS.get(h["vtep"])
        if h["name"] != want_name:
            plan.refuse(f"{c3}: the restricted tenant's host on {h['vtep']} is {h['name']}, C3 hard-codes "
                        f"{want_name} (c3/way2-openflow/apply.sh:75)")
        want_if = K.C3_IOT_HOST_INTERFACE.format(host=h["name"])
        if h["interface"] != want_if:
            plan.refuse(f"{c3}: host {h['name']}'s interface is {h['interface']}, C3 uses {want_if} "
                        f"(c3/way2-openflow/apply.sh:76)")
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
                plan.add("create", "bridge", where)
            elif x["kind"] == "vxlan":
                vx = x["vxlan"]
                plan.add("create", "vxlan", where, f"id {vx['id']} local {vx['local']} remote {vx['remote']} "
                                                   f"dstport {vx['port']} mtu {x['mtu']}")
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
            plan.add("update", "vxlan", where, ", ".join(diffs) + " (delete and re-create)")
            same = False
        if x["mtu"] is not None and have["mtu"] != x["mtu"]:
            plan.add("update", "link", where, f"mtu {have['mtu']} -> {x['mtu']}")
            same = False
        if have["master"] != x["master"]:
            area = "C3" if (ns, name) in ovs_ports else "C2"     # C3's apply.sh does "nomaster" for its ports
            plan.add("update", "link", where, f"master {have['master'] or 'none'} -> {x['master'] or 'none'}", area)
            same = False
        if not have["up"]:
            plan.add("update", "link", where, "down -> up")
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
    address there is "- delete". "lo" is not named by the intent (RENDER adds it for 127.0.0.1/8 and the VTEP /32),
    so an extra address on lo, or on any interface not in the intent, stays "! unexpected"."""
    want = {(a["ns"], a["dev"], a["address"]) for a in desired["addresses"]}
    owned = {(x["ns"], x["name"]) for x in desired["links"] if x["kind"] != "loopback"}
    for ns, dev, addr in sorted(want):
        if ns not in live["namespaces"]:
            continue
        if (dev, addr) in live["addresses"][ns]:
            plan.ok()
        else:
            plan.add("create", "address", f"{ns}/{dev}", addr)
    for ns in desired["namespaces"]:
        for dev, addr in sorted(live["addresses"].get(ns, [])):
            if (ns, dev, addr) in want:
                continue
            if (ns, dev) in owned:
                plan.add("delete", "address", f"{ns}/{dev}", addr)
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
            for r in list(w):                            # same gateway, other metric: one update
                same_gw = [x for x in h if x["gateway"] == r["gateway"]]
                if same_gw:
                    old = same_gw[0]
                    h.remove(old)
                    w.remove(r)
                    plan.add("update", "route", f"{ns} {dst} via {r['gateway']}",
                             f"metric {old['metric']} -> {r['metric']}")
            for r in w:
                plan.add("create", "route", f"{ns} {_route_text(r)}")
            for r in h:
                plan.add("delete", "route", f"{ns} {_route_text(r)}")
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
            plan.add("update", "sysctl", f"{s['ns']} {s['key']}", f"{have} -> {s['value']}")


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
    plan.actions.sort(key=lambda a: (a["area"] != "C2", a["op"] == "unexpected"))   # C2 first; stable
    return plan


# ---------------------------------------------------------------------------------------------------
# Loading c4/build/, printing, plan.json, lock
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


def take_lock():
    """fcntl.flock on K.LOCK_PATH, waiting up to K.LOCK_WAIT_SECONDS. Returns the open file or None."""
    f = open(K.LOCK_PATH, "a")
    deadline = time.monotonic() + K.LOCK_WAIT_SECONDS
    while True:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return f
        except BlockingIOError:
            if time.monotonic() >= deadline:
                f.close()
                return None
            time.sleep(0.2)


def print_plan(plan, intent, commit, build):
    if commit == "MISSING":              # not started through c4/pipeline.sh (DaoPhang's M3 answer 7)
        print(f"PLAN  test build {build}/ (no COMMIT/INTENT from c4/pipeline.sh)")
    else:
        print(f"PLAN  intent {intent} @ {commit}")
    for a in plan.actions:
        sym, word = OPS[a["op"]]
        tail = "   [C3 area]" if a["area"] == "C3" else ""
        print(f"  {sym} {word:<11} {a['kind']} {a['key']}" + (f"  {a['detail']}" if a["detail"] else "") + tail)
    print(f"  = {plan.unchanged} resources unchanged")
    counts = {op: sum(1 for a in plan.actions if a["op"] == op) for op in OPS}
    print(f"Plan: {counts['create']} to create, {counts['update']} to update, {counts['delete']} to delete, "
          f"{counts['unexpected']} unexpected.")


def main(argv):
    show = "--show-commands" in argv
    args = [a for a in argv if a != "--show-commands"]
    if len(args) > 1:
        print("usage: python3 c4/plan.py [BUILD_DIR] [--show-commands]", file=sys.stderr)
        return 2
    build = args[0] if args else K.BUILD_DIR
    commit = os.environ.get("COMMIT") or "MISSING"
    intent = "(test build)" if commit == "MISSING" else os.environ.get("INTENT", "c1/intent/teras-hub.yaml")
    print(f"-- PLAN: {build}/ against the live network (read-only)")
    try:
        desired, routes, nft_want, flow_count, apply_env, rendered, digests = load_build(build)
        c3_policy = {k: v for k, v in read_env_values(C3_POLICY_ENV).items() if k in K.POLICY_ENV_KEYS}
    except (OSError, ValueError, KeyError, L.LiveError) as e:
        print(f"PLAN ERROR: {e} (exit 2, could not run)")
        return 2
    lock = take_lock()
    if lock is None:
        print(f"PLAN ERROR: another pipeline run holds {K.LOCK_PATH}; waited {K.LOCK_WAIT_SECONDS} s "
              f"(exit 2, could not run)")
        return 2
    try:
        live = L.read_live(desired, build)
    except L.LiveError as e:
        print(f"PLAN ERROR: {e} (exit 2, could not run)")
        return 2
    finally:
        lock.close()
    plan = compare(desired, routes, nft_want, flow_count, apply_env, rendered, c3_policy, live)
    print_plan(plan, intent, commit, build)
    if show:
        print("Read-only commands run:")
        for c in L.COMMANDS_RUN:
            print(f"  $ {c}")
    plan_json = os.path.join(build, "plan.json")
    if plan.refusals:
        if os.path.exists(plan_json):
            os.remove(plan_json)
        print(f"PLAN REFUSED (exit 1): {len(plan.refusals)} reason(s). Nothing will be applied; no plan.json.")
        for r in plan.refusals:
            print(f"  - {r}")
        return 1
    record = {"intent": intent, "commit": commit, "intent_clean": os.environ.get("INTENT_CLEAN") or "MISSING",
              "build_sha256": digests, "actions": plan.changes(), "unexpected": plan.unexpected(),
              "unchanged": plan.unchanged, "calls_c3_apply": calls_c3(plan, desired)}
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

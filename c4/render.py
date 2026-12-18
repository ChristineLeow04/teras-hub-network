#!/usr/bin/env python3
"""C4 stage 2, RENDER: turn the intent into the files later stages use. Writes only to c4/build/.

Usage (from the repo root, inside the pipeline image; c4/run.sh runs CHECK first):
    python3 c4/render.py [INTENT] [OUTDIR]
        INTENT  intent file (default c1/intent/teras-hub.yaml)
        OUTDIR  output folder (default c4/build); must be c4/build or a folder inside it

It runs the C1 gate again itself (validate + semantic_check), so it never renders a rejected intent,
even when started without c4/run.sh. Files written:
    policy.env          C3's 7 keys (c4/constants.py POLICY_ENV_KEYS), in the format c3/policy.env uses (M2)
    apply.env           IMPLEMENTATION=openflow|nftables and STATEFUL=1|0, from access-policy/implementation and
                        access-policy/stateful (APPLY reads only files in c4/build/, never the intent) (M2)
    routes              one route per line: "<namespace> <destination> via <gateway> [metric <n>]" (M2)
    desired-state.json  namespaces, interfaces (kind, MTU, master, VXLAN id/local/remote/port), addresses,
                        router sysctls, and the C3 area's expected OVS settings and values (M3). M10a: also ::1/128
                        on every lo and each host's ipv6-address (in c4/ipv6.py's text form; IPv6 tenant-only)
    ovs-iot.flows       COMPARISON ONLY: the flow table C3's apply.sh writes (design N1) (M3)
    nft/<vtep>.c3_underlay.json  COMPARISON ONLY: the inet c3_underlay table, as "nft -j -s" lists it (M3)
    api-settings.json   curveball (ADR-012): the API's token-lifetime, clients (name, role, secret-env: the NAME of
                        the variable that holds the secret, never the secret) and revoked token IDs. APPLY installs
                        it as c4/build/api/settings.json, which the running API reads

Rules (design review 2026-12-06):
    - VTEP "A" and "B" are the two VTEP names in sorted order. More (or fewer) than two VTEPs is refused.
    - More than one restricted tenant is refused (policy.env has one set of IOT_* keys).
    - The nft peer comes from accept-vxlan-from: more than one address is refused, and each VTEP must
      accept exactly the other VTEP's address (the two must agree). C3 writes the peer as the other
      VTEP's *_IP, so this check is what makes that equivalent to the intent.
    - A VTEP with an IPv6 value in its address fields (constants.VTEP_ADDRESS_FIELDS) or in accept-vxlan-from is
      refused until M10b: the nft file keeps C3's "VXLAN over IPv6 not in use" rule, which is right only while
      policy.env has no VTEP_*_IP6 (ADR-011).
    - VTEP routes: destination = the other VTEP's address /32, one route per path, via the path router's
      address on the link between this VTEP and that router, with the path's metric.
      Router routes: on each path router, to each VTEP's address /32, via that VTEP's address on their link
      (no metric). Routers that are not on a path get no routes.
    - Exactly one OVS bridge, and it must carry the restricted tenant (C3's apply.sh builds one, ovs-iot) (M3).
Output is sorted and has no timestamps, so the same intent always gives the same bytes. RENDER holds the pipeline
lock (c4/lock.py: flock on c4/build/.pipeline.lock, 10 s, else exit 2) while it runs, unless c4/run.sh holds it.

Exit codes (pipeline scheme, see c4/run.sh): 0 = rendered, 1 = intent rejected by CHECK or refused by
RENDER (nothing written), 2 = could not run (bad arguments, missing file, OUTDIR outside c4/build, or an
unexpected error: a crash is reported as 2, never as 1, so it cannot be mistaken for a refusal).
"""
import ipaddress
import json
import os
import re
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(REPO, "c1"))
sys.path.insert(0, HERE)

import constants as K                                   # noqa: E402  (c4/constants.py)
import ipv6 as IPV6                                     # noqa: E402  (c4/ipv6.py, M10a)
import lock as LK                                       # noqa: E402  (c4/lock.py)
from semantic_check import semantic_check               # noqa: E402  (c1/semantic_check.py)
from validate import IntentError, load_yaml, validate   # noqa: E402  (c1/validate.py)

DEFAULT_INTENT = os.path.join("c1", "intent", "teras-hub.yaml")
SAFE_VALUE = re.compile(r"^[A-Za-z0-9._-]+$")            # what an unquoted policy.env value may contain


class RenderRefused(Exception):
    """The intent is valid, but RENDER cannot express it in the files C2/C3 use."""


def _list(value):
    return value if isinstance(value, list) else []


def _vteps(data):
    """The two VTEPs as (A, B), sorted by name, after the rules on count and peering."""
    vteps = sorted(_list(data.get("underlay", {}).get("vtep")), key=lambda v: v["name"])
    if len(vteps) != K.POLICY_ENV_VTEPS:
        names = ", ".join(v["name"] for v in vteps)
        raise RenderRefused(f"exactly {K.POLICY_ENV_VTEPS} VTEPs are supported (policy.env has *_A and *_B "
                            f"keys), the intent has {len(vteps)}: {names}")
    a, b = vteps
    for this, other in ((a, b), (b, a)):
        peers = _list(this.get("accept-vxlan-from"))
        # ADR-011 stage 1: the nft file always has C3's "VXLAN over IPv6 not in use" rule, because policy.env has no
        # VTEP_A_IP6/VTEP_B_IP6. Until M10b renders both, refuse an IPv6 value in the VTEP's underlay address fields,
        # by exact name (K.VTEP_ADDRESS_FIELDS), or in accept-vxlan-from. Tenant host IPv6 (M9a) is not under a VTEP.
        v6 = [f"{f} {this[f]}" for f in K.VTEP_ADDRESS_FIELDS if ":" in str(this.get(f) or "")]
        v6 += [f"accept-vxlan-from {p}" for p in peers if ":" in str(p)]
        if v6:
            raise RenderRefused(f"VTEP {this['name']} has IPv6 ({', '.join(v6)}): RENDER does not render VTEP IPv6 "
                                f"yet (M10b). policy.env has no VTEP_A_IP6/VTEP_B_IP6 and the nft file keeps "
                                f"\"{K.NFT_V6_OFF_COMMENT}\" (ADR-011 stage 1); render both first")
        if len(peers) != 1:
            raise RenderRefused(f"VTEP {this['name']}: accept-vxlan-from must have exactly one address "
                                f"(C3's nft rule takes one peer), it has {len(peers)}: {', '.join(peers)}")
        if peers[0] != other["address"]:
            raise RenderRefused(f"VTEP {this['name']} accepts VXLAN from {peers[0]}, but the other VTEP "
                                f"({other['name']}) has address {other['address']}: they must agree")
    return a, b


def _restricted_tenant(data):
    """The one restricted tenant's intent entry and its access-policy entry."""
    restricted = _list(data.get("access-policy", {}).get("restricted-tenant"))
    if len(restricted) != K.POLICY_ENV_RESTRICTED_TENANTS:
        names = ", ".join(r["tenant"] for r in restricted)
        raise RenderRefused(f"exactly {K.POLICY_ENV_RESTRICTED_TENANTS} restricted tenant is supported "
                            f"(policy.env has one set of IOT_* keys), the intent has {len(restricted)}: {names}")
    policy = restricted[0]
    for tenant in _list(data.get("tenants", {}).get("tenant")):
        if tenant["name"] == policy["tenant"]:
            return tenant, policy
    raise RenderRefused(f"restricted tenant {policy['tenant']} is not in tenants/tenant")


def _port_on(tenant, vtep):
    """The tenant's vtep-port on this VTEP (exactly one host of the tenant must sit there)."""
    ports = [h["vtep-port"] for h in _list(tenant.get("host")) if h["vtep"] == vtep["name"]]
    if len(ports) != 1:
        raise RenderRefused(f"tenant {tenant['name']} must have exactly one host on VTEP {vtep['name']} "
                            f"(policy.env has one IOT_PORT per VTEP), it has {len(ports)}")
    return ports[0]


def render_policy_env(data):
    """Values for C3's policy.env, as an ordered list of (key, value, quoted)."""
    a, b = _vteps(data)
    tenant, policy = _restricted_tenant(data)
    vnis = sorted(int(v) for v in _list(data["access-policy"].get("allowed-vni")))
    tcp = sorted({int(r["port"]) for r in _list(policy.get("allow")) if r.get("protocol") == "tcp"})
    values = {
        "VTEP_A_IP": (a["address"], False),
        "VTEP_B_IP": (b["address"], False),
        "ALLOWED_VNIS": (" ".join(str(v) for v in vnis), True),
        "IOT_BRIDGE": (tenant["bridge"], False),
        "IOT_PORT_A": (_port_on(tenant, a), False),
        "IOT_PORT_B": (_port_on(tenant, b), False),
        "IOT_ALLOWED_TCP_PORTS": (" ".join(str(p) for p in tcp), True),
    }
    out = []
    for key in K.POLICY_ENV_KEYS:
        value, quoted = values[key]
        if not all(SAFE_VALUE.match(part) for part in value.split(" ")):
            raise RenderRefused(f"policy.env {key}: value {value!r} has characters a shell file cannot hold safely")
        out.append((key, value, quoted))
    return out


def render_apply_env(data):
    """Values for apply.env, with the YANG defaults: implementation openflow, stateful true."""
    policy = data.get("access-policy", {})
    implementation = policy.get("implementation", "openflow")
    stateful = policy.get("stateful", True)
    return [("IMPLEMENTATION", implementation, False), ("STATEFUL", "1" if stateful else "0", False)]


def _link_between(data, node1, node2):
    """The (node1 end, node2 end) of the one link joining two nodes."""
    found = []
    for link in _list(data.get("underlay", {}).get("link")):
        ends = {e["node"]: e for e in _list(link.get("end"))}
        if node1 in ends and node2 in ends and node1 != node2:
            found.append((ends[node1], ends[node2]))
    if len(found) != 1:
        raise RenderRefused(f"exactly one link must join {node1} and {node2} to render the route, "
                            f"the intent has {len(found)}")
    return found[0]


def render_routes(data):
    """Desired routes as sorted (namespace, destination, gateway, metric or None)."""
    a, b = _vteps(data)
    paths = _list(data.get("underlay", {}).get("path"))
    routes = []
    for this, other in ((a, b), (b, a)):
        dest = f"{ipaddress.ip_address(other['address'])}/{K.VTEP_PREFIX_LEN}"
        for path in paths:
            _vtep_end, router_end = _link_between(data, this["name"], path["name"])
            routes.append((this["name"], dest, router_end["address"], int(path["metric"])))
    for path in paths:
        for vtep in (a, b):
            _router_end, vtep_end = _link_between(data, path["name"], vtep["name"])
            dest = f"{ipaddress.ip_address(vtep['address'])}/{K.VTEP_PREFIX_LEN}"
            routes.append((path["name"], dest, vtep_end["address"], None))
    return sorted(routes, key=lambda r: (r[0], r[1], -1 if r[3] is None else r[3], r[2]))


def _ovs_bridge(data, tenant):
    """The one OVS bridge, which must carry the restricted tenant (C3 builds one bridge, ovs-iot)."""
    bridges = _list(data.get("ovs", {}).get("bridge"))
    if len(bridges) != 1 or bridges[0].get("tenant") != tenant["name"]:
        names = ", ".join(f"{b.get('name')} (tenant {b.get('tenant')})" for b in bridges)
        raise RenderRefused(f"exactly 1 OVS bridge is supported, for the restricted tenant {tenant['name']} "
                            f"(C3's apply.sh builds one bridge), the intent has {len(bridges)}: {names}")
    return bridges[0]


def _iot_host_on(tenant, vtep):
    """The restricted tenant's one host on this VTEP (exactly one, checked by _port_on)."""
    _port_on(tenant, vtep)
    return [h for h in _list(tenant.get("host")) if h["vtep"] == vtep["name"]][0]


def _link(ns, name, kind, mtu=None, master=None, vxlan=None):
    """One interface in the desired state. mtu None = not checked; master None = must have no master."""
    return {"ns": ns, "name": name, "kind": kind, "mtu": mtu, "master": master, "vxlan": vxlan}


def render_desired_state(data):
    """Desired state of every object PLAN compares, except routes (in "routes") and the C3 area's flows and
    nft rules (in the comparison-only files). Lists are sorted, so the same intent gives the same bytes."""
    a, b = _vteps(data)
    vteps = (a, b)
    underlay = data.get("underlay", {})
    tenants = _list(data.get("tenants", {}).get("tenant"))
    policy = data.get("access-policy", {})
    implementation = policy.get("implementation", "openflow")
    dstport = int(underlay.get("vxlan-dstport", 4789))
    iot, _policy = _restricted_tenant(data)
    ovs_bridge = _ovs_bridge(data, iot)
    routers = [r["name"] for r in _list(underlay.get("router"))]

    namespaces = [v["name"] for v in vteps] + routers + [h["name"] for t in tenants for h in _list(t.get("host"))]
    links = [_link(ns, K.LOOPBACK, "loopback") for ns in namespaces]
    addresses = [{"ns": ns, "dev": K.LOOPBACK, "address": K.LOOPBACK_ADDRESS} for ns in namespaces]
    addresses += [{"ns": ns, "dev": K.LOOPBACK, "address": K.LOOPBACK_ADDRESS6} for ns in namespaces]   # M10a
    for v in vteps:
        addresses.append({"ns": v["name"], "dev": K.LOOPBACK, "address": f"{v['address']}/{K.VTEP_PREFIX_LEN}"})
    for link in _list(underlay.get("link")):
        for end in _list(link.get("end")):
            links.append(_link(end["node"], end["interface"], "veth"))
            addresses.append({"ns": end["node"], "dev": end["interface"],
                              "address": f"{end['address']}/{int(end['prefix-length'])}"})
    for t in tenants:
        mtu = int(t.get("mtu", 1450))
        in_ovs = t["name"] == iot["name"] and implementation == "openflow"   # Way 2: ports are in ovs-iot
        master = None if in_ovs else t["bridge"]
        for v in vteps:
            other = b if v is a else a
            links.append(_link(v["name"], t["bridge"], "bridge"))
            links.append(_link(v["name"], t["vxlan-interface"], "vxlan", mtu, master,
                               {"id": int(t["vni"]), "local": v["address"], "remote": other["address"],
                                "port": dstport}))
        for h in _list(t.get("host")):
            links.append(_link(h["vtep"], h["vtep-port"], "veth", mtu, master))
            links.append(_link(h["name"], h["interface"], "veth", mtu))
            addresses.append({"ns": h["name"], "dev": h["interface"],
                              "address": f"{h['address']}/{int(h.get('prefix-length', 24))}"})
            if h.get("ipv6-address") is not None:                 # M10a: optional; building-iot has none
                addresses.append({"ns": h["name"], "dev": h["interface"],
                                  "address": IPV6.canonical(h["ipv6-address"],
                                                            h.get("ipv6-prefix-length", K.IPV6_DEFAULT_PREFIX_LENGTH))})

    ovs = []
    tx_off = []
    for v in vteps:
        host = _iot_host_on(iot, v)
        ovs.append({"vtep": v["name"], "bridge": ovs_bridge["name"],
                    "fail_mode": ovs_bridge.get("fail-mode", "secure"),
                    "datapath_type": K.OVS_DATAPATH_TYPE, "controller": K.OVS_CONTROLLER,
                    "ports": sorted([host["vtep-port"], iot["vxlan-interface"]]),
                    "devices": sorted([ovs_bridge["name"], K.OVS_DATAPATH_DEVICE])})
        tx_off.append({"ns": host["name"], "dev": host["interface"]})
    c3_values = {
        "vxlan_dstport": dstport,
        "ovs_bridge": ovs_bridge["name"],
        "iot_vxlan_interface": iot["vxlan-interface"],
        "iot_hosts": [{"vtep": v["name"], "name": _iot_host_on(iot, v)["name"],
                       "interface": _iot_host_on(iot, v)["interface"]} for v in vteps],
    }
    return {
        "namespaces": sorted(namespaces),
        "links": sorted(links, key=lambda x: (x["ns"], x["name"])),
        "addresses": sorted(addresses, key=lambda x: (x["ns"], x["dev"], x["address"])),
        "sysctls": [{"ns": r, "key": K.ROUTER_SYSCTL, "value": str(K.ROUTER_IP_FORWARD)} for r in sorted(routers)],
        "c3": {
            "implementation": implementation,
            "values": c3_values,
            "ovs": ovs,
            "tx_checksum_off": tx_off,
            "nft_tables": {v["name"]: [f"{K.NFT_UNDERLAY_FAMILY} {K.NFT_UNDERLAY_TABLE}"] for v in vteps},
            "flows_file": "ovs-iot.flows",
            "nft_files": {v["name"]: f"nft/{v['name']}.{K.NFT_UNDERLAY_TABLE}.json" for v in vteps},
        },
    }


def render_flows(data):
    """ovs-iot.flows, for COMPARISON ONLY: the flow table C3's apply.sh writes from the same policy.env values
    (constants C3_FLOWS_*). One flow per line, in C3's syntax; diff-flows reads this form (no header, no stats)."""
    env = {k: v for k, v, _q in render_policy_env(data)}
    stateful = dict((k, v) for k, v, _q in render_apply_env(data))["STATEFUL"] == "1"
    head, per_port, tail = K.C3_FLOWS_STATEFUL if stateful else K.C3_FLOWS_STATELESS
    lines = list(head)
    for port in env["IOT_ALLOWED_TCP_PORTS"].split():
        lines += [f.format(port=port) for f in per_port]
    return lines + list(tail)


def render_nft(data):
    """{vtep name: nft JSON} for COMPARISON ONLY: the inet c3_underlay table C3's batch writes
    (c3/way1-nftables/apply.sh:26-39), in the form "nft -j -s list table" prints it, without handles and
    metainfo (PLAN strips those from the live output before comparing)."""
    a, b = _vteps(data)
    vnis = sorted(int(v) for v in _list(data["access-policy"].get("allowed-vni")))
    # nft lists a one-element set as the plain value (probe c4/tests/probe_nft_single_vni.sh, M3 answer 6)
    fam, table, chain = K.NFT_UNDERLAY_FAMILY, K.NFT_UNDERLAY_TABLE, K.NFT_UNDERLAY_CHAIN
    dport = {"match": {"op": "==", "left": {"payload": {"protocol": "udp", "field": "dport"}},
                       "right": K.C3_VXLAN_DSTPORT}}
    out = {}
    for v in (a, b):
        peer = _list(v.get("accept-vxlan-from"))[0]      # _vteps() checked: one address, the other VTEP's
        rules = [
            (K.NFT_PEER_COMMENT, [dport, {"match": {"op": "!=", "left": {"payload": {"protocol": "ip",
                                                                                   "field": "saddr"}},
                                                     "right": peer}}]),
            # The intent has no IPv6 VTEP addresses yet, so C3 drops all VXLAN that arrives over IPv6.
            (K.NFT_V6_OFF_COMMENT, [dport, {"match": {"op": "==", "left": {"meta": {"key": "nfproto"}},
                                                       "right": "ipv6"}}]),
            (K.NFT_VNI_COMMENT, [dport, {"match": {"op": "!=", "left": {"payload": dict(K.NFT_VNI_PAYLOAD)},
                                                    "right": vnis[0] if len(vnis) == 1 else {"set": vnis}}}]),
        ]
        objects = [{"table": {"family": fam, "name": table}},
                   {"chain": dict({"family": fam, "table": table, "name": chain}, **K.NFT_UNDERLAY_CHAIN_SPEC)}]
        for comment, match in rules:
            objects.append({"rule": {"family": fam, "table": table, "chain": chain, "comment": comment,
                                     "expr": match + [{"counter": None}, {"drop": None}]}})
        out[v["name"]] = {"nftables": objects}
    return out


def _env_text(intent, entries):
    lines = [f"# Generated by c4/render.py from {intent}. Do not edit: change the intent."]
    for key, value, quoted in entries:
        lines.append(f'{key}="{value}"' if quoted else f"{key}={value}")
    return "\n".join(lines) + "\n"


def _routes_text(intent, routes):
    lines = [f"# Generated by c4/render.py from {intent}. Do not edit: change the intent.",
             "# <namespace> <destination> via <gateway> [metric <n>]"]
    for ns, dest, gw, metric in routes:
        lines.append(f"{ns} {dest} via {gw}" + ("" if metric is None else f" metric {metric}"))
    return "\n".join(lines) + "\n"


def _json_text(obj):
    return json.dumps(obj, indent=2, sort_keys=True) + "\n"


def render_api_settings(data):
    """Curveball (ADR-012): the API settings from the intent's api container. No container: no client, so the API
    accepts no login. Clients are sorted by name and revoked IDs sorted, so the same intent gives the same bytes."""
    api = data.get("api") or {}
    clients = [{"name": c["name"], "role": c["role"], "secret-env": c["secret-env"]}
               for c in _list(api.get("client"))]
    return {"token-lifetime": api.get("token-lifetime"),
            "client": sorted(clients, key=lambda c: c["name"]),
            "revoked-token": sorted(_list(api.get("revoked-token")))}


def render(data, intent):
    """All output files as {path inside OUTDIR: text}. Raises RenderRefused; writes nothing."""
    files = {
        "policy.env": _env_text(intent, render_policy_env(data)),
        "apply.env": _env_text(intent, render_apply_env(data)),
        "routes": _routes_text(intent, render_routes(data)),
        "desired-state.json": _json_text(render_desired_state(data)),
        "ovs-iot.flows": "\n".join(render_flows(data)) + "\n",
        K.API_SETTINGS_RENDERED: _json_text(render_api_settings(data)),
    }
    for vtep, nft in render_nft(data).items():
        files[f"nft/{vtep}.{K.NFT_UNDERLAY_TABLE}.json"] = _json_text(nft)
    return files


def _inside_build(outdir):
    build = os.path.realpath(os.path.join(REPO, K.BUILD_DIR))
    real = os.path.realpath(outdir)
    return real == build or real.startswith(build + os.sep)


def _write(outdir, files):
    """Write each file atomically (temporary file in the same folder, then rename)."""
    os.makedirs(outdir, exist_ok=True)
    for name in sorted(files):
        folder = os.path.join(outdir, os.path.dirname(name))
        os.makedirs(folder, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=folder, prefix=f".{os.path.basename(name)}.")
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(files[name])
        os.chmod(tmp, 0o644)
        os.replace(tmp, os.path.join(outdir, name))


def main(argv):
    """Take the pipeline lock (unless c4/run.sh already holds it for the whole stage), then render under it."""
    lock = None
    if not LK.held():
        lock = LK.take()
        if lock is None:
            print(f"RENDER ERROR: {LK.BUSY}")
            return 2
    try:
        return render_main(argv)
    finally:
        if lock is not None:
            lock.close()


def render_main(argv):
    if len(argv) > 2:
        print("usage: python3 c4/render.py [INTENT] [OUTDIR]", file=sys.stderr)
        return 2
    intent = argv[0] if len(argv) > 0 else DEFAULT_INTENT
    outdir = argv[1] if len(argv) > 1 else K.BUILD_DIR
    if not os.path.isfile(intent):
        print(f"ERROR: intent file not found: {intent}", file=sys.stderr)
        return 2
    if not _inside_build(outdir):
        print(f"ERROR: RENDER writes only to {K.BUILD_DIR}/ (or a folder inside it), not to {outdir}",
              file=sys.stderr)
        return 2

    print(f"-- RENDER: {intent} -> {outdir}/")
    ok, messages = validate(intent)                          # the C1 gate again: never render a bad intent
    if not ok:
        print("\n".join(messages))
        print(f"RENDER REFUSED: {intent} is not YANG-valid (run c4/check.sh). Nothing was written.")
        return 1
    try:
        data = load_yaml(intent)
    except IntentError as e:
        print(f"RENDER REFUSED: {intent}: {e}. Nothing was written.")
        return 1
    problems = semantic_check(data)
    if problems:
        print("\n".join(problems))
        print(f"RENDER REFUSED: {intent} breaks semantic rules (run c4/check.sh). Nothing was written.")
        return 1
    try:
        files = render(data, intent)
    except RenderRefused as e:
        print(f"RENDER REFUSED: {e}. Nothing was written.")
        return 1

    _write(outdir, files)
    for name in sorted(files):
        print(f"wrote {os.path.join(outdir, name)}")
    print(f"RENDER OK: {intent}")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except Exception:                                        # a bug, not a refusal: report "could not run"
        import traceback
        traceback.print_exc()
        print("RENDER ERROR: unexpected failure (exit 2, could not run). Files already in place were not replaced.")
        sys.exit(2)

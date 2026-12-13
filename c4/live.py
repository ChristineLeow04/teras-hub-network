"""C4 M3: read the live network for PLAN. READ-ONLY.

Every command goes through run_read(), which refuses (LiveError, exit 2) any command that is not on the
read-only list in is_read_only(): "show"/"list"/"get"/"version" commands, "ovs-ofctl diff-flows" (compares,
changes nothing), "ethtool -k" (lowercase k: show offloads) and "sysctl -n" (print a value). Nothing here
starts a daemon or writes a setting. Runs inside the network container (teras-c4), from the repo root.

read_live(desired) returns one dict with the state PLAN compares (see the keys at the end of read_live).
"""
import json
import os
import subprocess

import constants as K
import ipv6 as IPV6        # M10a: one IPv6 text form (c4/ipv6.py)

COMMANDS_RUN = []          # every command run, in order (plan.py --show-commands prints them)


class LiveError(Exception):
    """A read failed in a way PLAN cannot interpret: report "could not run" (exit 2)."""


def is_read_only(argv):
    """True only for the read-only command forms PLAN uses (see the module docstring)."""
    a = list(argv)
    if a[:3] == ["ip", "netns", "exec"] and len(a) > 4:
        inner = a[4:]
        return (inner == ["nft", "-j", "list", "tables"]
                or (inner[:5] == ["nft", "-j", "-s", "list", "table"] and len(inner) == 7)
                or (inner[:2] == ["ethtool", "-k"] and len(inner) == 3)
                or (inner[:2] == ["sysctl", "-n"] and len(inner) == 3))
    if a == ["ip", "netns", "list"]:
        return True
    if a[:2] == ["ip", "-n"] and len(a) > 3:
        rest = a[3:]
        while rest and rest[0] in ("-d", "-j", "-4", "-6"):
            rest = rest[1:]
        return len(rest) == 2 and rest[0] in ("link", "addr", "route") and rest[1] == "show"
    if a[:2] == ["ovs-appctl", "-t"] and len(a) == 4 and a[3] == "version":
        return True
    if a[:2] == ["ovs-vsctl", K.OVS_VSCTL_TIMEOUT] and len(a) >= 3:
        return a[2] in ("list-br", "list-ports", "get-fail-mode", "get-controller") or \
            (a[2] == "get" and len(a) == 6)
    if a[:4] == ["ovs-ofctl", "-O", K.OPENFLOW_VERSION, "diff-flows"] and len(a) == 6:
        return True
    return False


def run_read(argv, vtep=None):
    """Run one read-only command (with OVS_RUNDIR for vtep, if given). Returns (exit code, stdout, stderr)."""
    if not is_read_only(argv):
        raise LiveError(f"refused to run a command that is not on the read-only list: {' '.join(argv)}")
    env = dict(os.environ)
    if vtep:
        env["OVS_RUNDIR"] = K.OVS_RUNDIR.format(vtep=vtep)
    COMMANDS_RUN.append((f"OVS_RUNDIR={env['OVS_RUNDIR']} " if vtep else "") + " ".join(argv))
    try:
        p = subprocess.run(argv, env=env, capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise LiveError(f"{' '.join(argv)}: {e}")
    return p.returncode, p.stdout, p.stderr


def _json(argv, vtep=None):
    rc, out, err = run_read(argv, vtep)
    if rc != 0:
        raise LiveError(f"{' '.join(argv)} exited {rc}: {err.strip()}")
    try:
        return json.loads(out) if out.strip() else []
    except ValueError as e:
        raise LiveError(f"{' '.join(argv)}: not JSON ({e})")


def _kind(dev):
    kind = dev.get("linkinfo", {}).get("info_kind")
    if kind:
        return kind
    return "loopback" if "LOOPBACK" in dev.get("flags", []) else "unknown"


def read_links(ns):
    """{name: {kind, mtu, master, up, vxlan}} from "ip -n NS -d -j link show" (fields: probe 4)."""
    links = {}
    for dev in _json(["ip", "-n", ns, "-d", "-j", "link", "show"]):
        info = dev.get("linkinfo", {}).get("info_data", {})
        vxlan = None
        if _kind(dev) == "vxlan":
            vxlan = {"id": info.get("id"), "local": info.get("local"), "remote": info.get("remote"),
                     "port": info.get("port")}
        links[dev["ifname"]] = {"kind": _kind(dev), "mtu": dev.get("mtu"), "master": dev.get("master"),
                                "up": "UP" in dev.get("flags", []), "vxlan": vxlan}
    return links


def read_addresses(ns):
    """[(dev, "address/len")]: IPv4 from "ip -n NS -4 -j addr show" (unchanged since M3), then (M10a) IPv6 from
    "ip -n NS -6 -j addr show", in c4/ipv6.py's text form. IPv6 addresses with scope "link" (fe80::, which the kernel
    makes on every interface, "protocol": "kernel_ll", M10a step 0) are skipped: they are owned by nobody. ::1/128 on
    lo has scope "host" and is kept (desired-state.json expects it). A "tentative" address (DAD running) is listed."""
    out = []
    for dev in _json(["ip", "-n", ns, "-4", "-j", "addr", "show"]):
        for a in dev.get("addr_info", []):
            out.append((dev["ifname"], f"{a['local']}/{a['prefixlen']}"))
    for dev in _json(["ip", "-n", ns, "-6", "-j", "addr", "show"]):
        for a in dev.get("addr_info", []):
            if a.get("family") != "inet6" or a.get("scope") == "link":
                continue
            out.append((dev["ifname"], IPV6.canonical(a["local"], a["prefixlen"])))
    return out


def read_routes(ns):
    """Main-table IPv4 routes: [{dst, gateway, metric, protocol}]; a host route's dst gets "/32"."""
    out = []
    for r in _json(["ip", "-n", ns, "-j", "route", "show"]):
        dst = r.get("dst", "")
        if dst and dst != "default" and "/" not in dst:
            dst += "/32"
        out.append({"dst": dst, "gateway": r.get("gateway"), "metric": r.get("metric"),
                    "protocol": r.get("protocol"), "dev": r.get("dev")})
    return out


def _strip_nft(objects):
    """nft JSON without metainfo and without handle fields (DaoPhang's answer 2)."""
    out = []
    for obj in objects:
        if "metainfo" in obj:
            continue
        obj = {k: {f: v for f, v in body.items() if f != "handle"} if isinstance(body, dict) else body
               for k, body in obj.items()}
        out.append(obj)
    return out


def read_nft(vtep):
    """(["family name", ...], objects of inet c3_underlay or None if the table is missing)."""
    tables = []
    for obj in _json(["ip", "netns", "exec", vtep, "nft", "-j", "list", "tables"]).get("nftables", []):
        if "table" in obj:
            tables.append(f"{obj['table']['family']} {obj['table']['name']}")
    wanted = f"{K.NFT_UNDERLAY_FAMILY} {K.NFT_UNDERLAY_TABLE}"
    objects = None
    if wanted in tables:
        objects = _strip_nft(_json(["ip", "netns", "exec", vtep, "nft", "-j", "-s", "list", "table",
                                    K.NFT_UNDERLAY_FAMILY, K.NFT_UNDERLAY_TABLE]).get("nftables", []))
    return sorted(tables), objects


def read_ovs(vtep, bridge, flows_file):
    """The C3 area's OVS state in one VTEP. Commands that need a daemon are skipped when it is down."""
    state = {"ovsdb": False, "vswitchd": False, "bridges": None, "fail_mode": None, "controller": None,
             "datapath_type": None, "ports": None, "flow_diff": None}
    state["ovsdb"] = run_read(["ovs-appctl", "-t", "ovsdb-server", "version"], vtep)[0] == 0
    state["vswitchd"] = run_read(["ovs-appctl", "-t", "ovs-vswitchd", "version"], vtep)[0] == 0
    if not state["ovsdb"]:
        return state
    vsctl = ["ovs-vsctl", K.OVS_VSCTL_TIMEOUT]
    rc, out, err = run_read(vsctl + ["list-br"], vtep)
    if rc != 0:
        raise LiveError(f"ovs-vsctl list-br in {vtep} exited {rc}: {err.strip()}")
    state["bridges"] = sorted(out.split())
    if bridge not in state["bridges"]:
        return state
    state["fail_mode"] = run_read(vsctl + ["get-fail-mode", bridge], vtep)[1].strip()
    state["controller"] = run_read(vsctl + ["get-controller", bridge], vtep)[1].split()
    state["datapath_type"] = run_read(vsctl + ["get", "bridge", bridge, "datapath_type"], vtep)[1].strip().strip('"')
    state["ports"] = sorted(run_read(vsctl + ["list-ports", bridge], vtep)[1].split())
    if state["vswitchd"]:
        rc, out, err = run_read(["ovs-ofctl", "-O", K.OPENFLOW_VERSION, "diff-flows", bridge, flows_file], vtep)
        if rc not in (0, 2):                        # probe 2: 0 = equal, 2 = different, 1 = could not compare
            raise LiveError(f"ovs-ofctl diff-flows in {vtep} exited {rc}: {err.strip()}")
        state["flow_diff"] = [(line[0], line[1:].strip()) for line in out.splitlines() if line[:1] in "+-"]
    return state


def read_tx_checksum(ns, dev):
    """'on' or 'off' from the "tx-checksumming:" line of ethtool -k (probe 5); None if not found."""
    rc, out, _err = run_read(["ip", "netns", "exec", ns, "ethtool", "-k", dev])
    for line in out.splitlines():
        if line.startswith("tx-checksumming:"):
            return line.split(":", 1)[1].split()[0]
    return None


def read_live(desired, build_dir):
    rc, out, err = run_read(["ip", "netns", "list"])
    if rc != 0:
        raise LiveError(f"ip netns list exited {rc}: {err.strip()}")
    namespaces = sorted(line.split()[0] for line in out.splitlines() if line.strip())
    live = {"namespaces": namespaces, "links": {}, "addresses": {}, "routes": {}, "sysctls": {},
            "ovs": {}, "nft": {}, "tx_checksum": {}}
    for ns in namespaces:
        live["links"][ns] = read_links(ns)
        live["addresses"][ns] = read_addresses(ns)
        live["routes"][ns] = read_routes(ns)
    for s in desired["sysctls"]:
        if s["ns"] in namespaces:
            rc, out, _err = run_read(["ip", "netns", "exec", s["ns"], "sysctl", "-n", s["key"]])
            live["sysctls"][(s["ns"], s["key"])] = out.strip() if rc == 0 else None
    c3 = desired["c3"]
    flows_file = os.path.join(build_dir, c3["flows_file"])
    for o in c3["ovs"]:
        if o["vtep"] in namespaces:
            live["ovs"][o["vtep"]] = read_ovs(o["vtep"], o["bridge"], flows_file)
            live["nft"][o["vtep"]] = read_nft(o["vtep"])
    for t in c3["tx_checksum_off"]:
        if t["ns"] in namespaces and t["dev"] in live["links"][t["ns"]]:
            live["tx_checksum"][(t["ns"], t["dev"])] = read_tx_checksum(t["ns"], t["dev"])
    return live

#!/usr/bin/env python3
"""C1 semantic checks: rules the YANG module cannot easily express.

Runs AFTER the YANG check (C4 runs validate.py first), so it may assume YANG-valid input.
It reads the same YAML the same way as validate.py (load_yaml, duplicate keys rejected).
Needs no credentials and no network; it only reads the intent file.

Usage (from the repo root, inside the pipeline image):
    python3 c1/semantic_check.py [INTENT]        (default: c1/intent/teras-hub.yaml)

Exit codes (same meaning as validate.py): 0 = all rules pass, 1 = a rule is broken
(or the file is not valid YAML / has a duplicate key), 2 = the check could not run
(missing file, bad arguments). Anything but 0 means: stop.

C4 imports semantic_check(data) and calls it after validate(). Every message starts with
a rule id in square brackets, for example "[peering-symmetric]"; the tests match on it.

Rules implemented (plan section 4.3, "Rules YANG cannot easily express"), in the order they run:
    [host-subnet]             all hosts in one tenant are in one network (address/prefix-length),
                              and no host uses the network or broadcast address of that network
                              (that part only for prefix lengths up to 30); the same for IPv6
                              (ipv6-address/ipv6-prefix-length), where the unusable address is the
                              subnet-router anycast address (prefix lengths up to 126)
    [underlay-not-in-tenant]  no VTEP address (underlay/vtep/address) and no link end address
                              (underlay/link/end/address) is inside a tenant network
    [peering-symmetric]       if VTEP A accepts VXLAN from VTEP B, B also accepts it from A
    [tenant-vni-allowed]      every tenant's VNI is in access-policy/allowed-vni
    [paths-separate]          R1 and R2 are separate paths: every path's router has its own
                              direct link to every VTEP, and no link joins two path routers
    [link-same-subnet]        both ends of every link are in one network (same network address
                              and same prefix length)
    [interface-unique]        no interface name is used twice on the same node (link ends, tenant
                              bridges and VXLAN interfaces, VTEP ports, OVS bridges, host interfaces)
    [ipv6-in-block]           every host ipv6-address is inside fd00:4962::/32 (YANG checks it with
                              a pattern too; this check uses Python's ipaddress module)
"""
import argparse
import ipaddress
import os
import sys

# Read YAML exactly like the validation gate (same loader, duplicate keys rejected).
from validate import DEFAULT_INTENT, IntentError, load_yaml


def _as_list(value):
    """Return value as a list: None -> [], a list stays a list, anything else -> [value].

    YANG-valid input always has lists here; this only stops a crash on odd input.
    """
    if value is None:
        return []
    if isinstance(value, list):
        return value
    return [value]


def _as_dict(value):
    """Return value if it is a mapping, else an empty mapping (same reason as _as_list)."""
    return value if isinstance(value, dict) else {}


DEFAULT_PREFIX_LENGTH = 24   # the YANG default of tenants/tenant/host/prefix-length
DEFAULT_IPV6_PREFIX_LENGTH = 64   # the YANG default of tenants/tenant/host/ipv6-prefix-length
GROUP_IPV6_BLOCK = ipaddress.IPv6Network("fd00:4962::/32")   # the group's IPv6 block (typedef group-ipv6)


def _tenants(data):
    """All tenant entries (tenants/tenant), as mappings."""
    return [_as_dict(t) for t in _as_list(_as_dict(data.get("tenants")).get("tenant"))]


def _underlay(data):
    """The underlay container, as a mapping."""
    return _as_dict(data.get("underlay"))


def _vteps(data):
    """All VTEP entries (underlay/vtep), as mappings."""
    return [_as_dict(v) for v in _as_list(_underlay(data).get("vtep"))]


def _links(data):
    """All link entries (underlay/link), as mappings."""
    return [_as_dict(link) for link in _as_list(_underlay(data).get("link"))]


def _ends(link):
    """The end entries of one link (underlay/link/end), as mappings."""
    return [_as_dict(e) for e in _as_list(link.get("end"))]


def _hosts(tenant):
    """The host entries of one tenant (tenants/tenant/host), as mappings."""
    return [_as_dict(h) for h in _as_list(tenant.get("host"))]


def _end_interface(end):
    """A link end's address with its prefix length, e.g. IPv4Interface('10.62.0.1/30').

    Returns None if it cannot be read (cannot happen after YANG: address and
    prefix-length are mandatory, and prefix-length is 8..31).
    """
    try:
        return ipaddress.IPv4Interface(f"{end.get('address')}/{end.get('prefix-length')}")
    except ValueError:
        return None


def _host_interface(host):
    """A host's address with its prefix length, e.g. IPv4Interface('10.62.10.11/24').

    Returns None if it cannot be read (cannot happen after YANG: the address is a
    dotted IPv4 address and prefix-length is 8..32).
    """
    prefix_length = host.get("prefix-length", DEFAULT_PREFIX_LENGTH)
    try:
        return ipaddress.IPv4Interface(f"{host.get('address')}/{prefix_length}")
    except ValueError:
        return None


def _host_interface6(host):
    """A host's IPv6 address with its prefix length, e.g. IPv6Interface('fd00:4962:10::11/64').

    Returns None if the host has no ipv6-address (it is optional) or it cannot be read
    (cannot happen after YANG: group-ipv6 and ipv6-prefix-length 8..128).
    """
    if host.get("ipv6-address") is None:
        return None
    prefix_length = host.get("ipv6-prefix-length", DEFAULT_IPV6_PREFIX_LENGTH)
    try:
        return ipaddress.IPv6Interface(f"{host.get('ipv6-address')}/{prefix_length}")
    except ValueError:
        return None


def check_host_subnet(data):
    """[host-subnet] All hosts in one tenant are in one network, on a usable address.

    Checked once for IPv4 (address/prefix-length) and once for IPv6 (ipv6-address/
    ipv6-prefix-length, hosts that have one).
    A host's network comes from address/prefix-length (10.62.10.11/24 -> 10.62.10.0/24).
    The first host of a tenant sets the tenant's network; every other host must give the
    same network (same network address and same prefix length).
    IPv4: a host must not use the network address (first) or broadcast address (last) of its
    network. This part is checked only for prefix lengths up to 30 (decided by the owner):
    in a /31 both addresses are usable (RFC 3021), and two /32 hosts in one tenant are
    always in two networks, so the one-network part already rejects them.
    IPv6 has no broadcast address. A host must not use the subnet-router anycast address
    (the network address, RFC 4291 section 2.6.1), checked for prefix lengths up to 126:
    a /127 uses both addresses (RFC 6164), and /128 hosts are rejected by the one-network part.
    """
    messages = []
    for tenant in _tenants(data):
        hosts = [_as_dict(h) for h in _as_list(tenant.get("host"))]
        messages.extend(_one_network(tenant, hosts, _host_interface, _usable_ipv4))
        messages.extend(_one_network(tenant, hosts, _host_interface6, _usable_ipv6))
    return messages


def _usable_ipv4(where, iface):
    """[host-subnet] messages for an IPv4 host on the network or broadcast address."""
    net = iface.network
    messages = []
    if net.prefixlen <= 30 and iface.ip == net.network_address:
        messages.append(f"[host-subnet] {where} {iface} uses the network address of {net}")
    if net.prefixlen <= 30 and iface.ip == net.broadcast_address:
        messages.append(f"[host-subnet] {where} {iface} uses the broadcast address of {net}")
    return messages


def _usable_ipv6(where, iface):
    """[host-subnet] message for an IPv6 host on the subnet-router anycast address."""
    net = iface.network
    if net.prefixlen <= 126 and iface.ip == net.network_address:
        return [f"[host-subnet] {where} {iface} uses the subnet-router anycast address of {net} "
                f"(RFC 4291 section 2.6.1)"]
    return []


def _one_network(tenant, hosts, interface_of, usable):
    """[host-subnet] for one tenant and one address family (interface_of gives the address or None)."""
    messages = []
    first = None                                              # (host name, interface) of the first host
    for host in hosts:
        iface = interface_of(host)
        if iface is None:
            continue
        where = f"tenants/tenant[{tenant.get('name')}]/host[{host.get('name')}]"
        if first is None:
            first = (host.get("name"), iface)
        elif iface.network != first[1].network:
            messages.append(
                f"[host-subnet] {where} {iface} is in network {iface.network}, but "
                f"host[{first[0]}] {first[1]} is in network {first[1].network}: all hosts "
                f"of one tenant must be in one network")
        messages.extend(usable(where, iface))
    return messages


def check_ipv6_in_block(data):
    """[ipv6-in-block] Every IPv6 address is inside the group block fd00:4962::/32.

    YANG's group-ipv6 pattern already checks this. This rule checks it again with Python's
    ipaddress module, which reads every text form, in case a libyang version does not apply the
    pattern (as libyang 3 did not for group-ipv4 when it was based on ipv4-address-no-zone).
    M9a: host ipv6-address only (the underlay has no IPv6 yet).
    """
    messages = []
    for tenant in _tenants(data):
        for host in _hosts(tenant):
            text = host.get("ipv6-address")
            if text is None:
                continue
            where = f"tenants/tenant[{tenant.get('name')}]/host[{host.get('name')}] ipv6-address {text}"
            try:
                ip = ipaddress.IPv6Address(str(text))
            except ValueError:
                messages.append(f"[ipv6-in-block] {where} is not an IPv6 address")
                continue
            if ip.scope_id is not None:                           # Python 3.9+ reads "addr%zone"
                messages.append(f"[ipv6-in-block] {where} has a zone (%{ip.scope_id}); an intent address has none")
            elif ip not in GROUP_IPV6_BLOCK:
                messages.append(f"[ipv6-in-block] {where} is outside the group block {GROUP_IPV6_BLOCK}")
    return messages


def check_underlay_not_in_tenant(data):
    """[underlay-not-in-tenant] No underlay address is inside any tenant network.

    "Underlay addresses" = the underlay/vtep/address values and the underlay/link/end/address
    values. A tenant network = each host's address/prefix-length network, for every host of
    every tenant. Each (VTEP, tenant, network) and each (link, end, tenant, network) is
    reported once.
    """
    # Every underlay address with where it comes from: (key, text for the message, address).
    underlay = []
    for vtep in _vteps(data):
        try:
            vtep_ip = ipaddress.IPv4Address(vtep.get("address"))
        except ValueError:                                    # cannot happen after YANG
            continue
        underlay.append((("vtep", vtep.get("name")),
                         f"underlay/vtep[{vtep.get('name')}] address {vtep_ip}", vtep_ip))
    for link in _links(data):
        for end in _ends(link):
            try:
                end_ip = ipaddress.IPv4Address(end.get("address"))
            except ValueError:                                # cannot happen after YANG
                continue
            underlay.append((("link", link.get("name"), end.get("node")),
                             f"underlay/link[{link.get('name')}]/end[{end.get('node')}] "
                             f"(node {end.get('node')}, interface {end.get('interface')}) "
                             f"address {end_ip}", end_ip))

    messages = []
    reported = set()                                          # (underlay key, tenant name, network)
    for key, what, ip in underlay:
        for tenant in _tenants(data):
            for host in _hosts(tenant):
                iface = _host_interface(host)
                if iface is None or ip not in iface.network:
                    continue
                seen = (key, tenant.get("name"), iface.network)
                if seen in reported:
                    continue
                reported.add(seen)
                messages.append(
                    f"[underlay-not-in-tenant] {what} is inside "
                    f"tenants/tenant[{tenant.get('name')}] network "
                    f"{iface.network} (from host[{host.get('name')}] {iface})")
    return messages


def check_peering_symmetric(data):
    """[peering-symmetric] If VTEP A accepts VXLAN from B, then B accepts VXLAN from A.

    accept-vxlan-from holds peer addresses (a YANG leafref to underlay/vtep/address),
    so a peer is found by its address.
    """
    messages = []
    vteps = [_as_dict(v) for v in _as_list(_as_dict(data.get("underlay")).get("vtep"))]
    by_address = {v.get("address"): v for v in vteps}       # address -> VTEP entry
    for vtep in vteps:
        for peer_address in _as_list(vtep.get("accept-vxlan-from")):
            peer = by_address.get(peer_address)
            if peer is None:                                  # cannot happen after YANG (leafref)
                continue
            if vtep.get("address") not in _as_list(peer.get("accept-vxlan-from")):
                messages.append(
                    f"[peering-symmetric] underlay/vtep[{vtep.get('name')}] accepts VXLAN from "
                    f"{peer_address} ({peer.get('name')}), but underlay/vtep[{peer.get('name')}]/"
                    f"accept-vxlan-from does not contain {vtep.get('address')} ({vtep.get('name')})")
    return messages


def check_tenant_vni_allowed(data):
    """[tenant-vni-allowed] Every tenant's VNI is in access-policy/allowed-vni.

    C3 drops VXLAN packets with any other VNI, so a tenant missing from the list is cut off.
    (YANG already checks the other direction: allowed-vni is a leafref to a tenant VNI.)
    """
    messages = []
    allowed = _as_list(_as_dict(data.get("access-policy")).get("allowed-vni"))
    for tenant in _tenants(data):
        if tenant.get("vni") not in allowed:
            messages.append(
                f"[tenant-vni-allowed] tenants/tenant[{tenant.get('name')}] has vni "
                f"{tenant.get('vni')}, which is not in access-policy/allowed-vni {allowed}: "
                f"the pipeline would drop this tenant's VXLAN traffic")
    return messages


def check_paths_separate(data):
    """[paths-separate] R1 and R2 are separate paths.

    A path's name is a router (YANG leafref to underlay/router/name). For every path
    router R and every VTEP V in underlay/vtep, there must be a link whose two end nodes
    are exactly {V, R}: each path reaches each VTEP over its own direct link.
    Also, no link may join two routers that are both paths: traffic on one path could
    then cross the other. Each missing (VTEP, router) link and each such router-router
    link is reported once.
    """
    messages = []
    path_routers = []                                         # path names in intent order, no repeats
    for path in [_as_dict(p) for p in _as_list(_underlay(data).get("path"))]:
        if path.get("name") is not None and path.get("name") not in path_routers:
            path_routers.append(path.get("name"))
    vtep_names = []
    for vtep in _vteps(data):
        if vtep.get("name") is not None and vtep.get("name") not in vtep_names:
            vtep_names.append(vtep.get("name"))
    links = [(link.get("name"), [e.get("node") for e in _ends(link)]) for link in _links(data)]
    node_sets = {frozenset(nodes) for _, nodes in links if len(nodes) == 2}

    for router in path_routers:
        for vtep in vtep_names:
            if frozenset((vtep, router)) not in node_sets:
                messages.append(
                    f"[paths-separate] underlay/path[{router}]: no underlay/link has exactly the "
                    f"two ends {vtep} and {router}, so path {router} has no direct link of its own "
                    f"to underlay/vtep[{vtep}]")
    for name, nodes in links:
        routers = []                                          # path routers on this link, no repeats
        for node in nodes:
            if node in path_routers and node not in routers:
                routers.append(node)
        if len(routers) >= 2:
            messages.append(
                f"[paths-separate] underlay/link[{name}] joins routers {' and '.join(routers)}, "
                f"which are {'both' if len(routers) == 2 else 'all'} paths (underlay/path): "
                f"traffic on one path could cross the other")
    return messages


def check_link_same_subnet(data):
    """[link-same-subnet] Both ends of every link are in one network.

    An end's network comes from address/prefix-length (10.62.0.1/30 -> 10.62.0.0/30).
    The first end of a link sets the network; the other end must give the same network
    (same network address and same prefix length).
    """
    messages = []
    for link in _links(data):
        first = None                                          # (node, interface) of the first end
        for end in _ends(link):
            iface = _end_interface(end)
            if iface is None:
                continue
            if first is None:
                first = (end.get("node"), iface)
            elif iface.network != first[1].network:
                messages.append(
                    f"[link-same-subnet] underlay/link[{link.get('name')}]/end[{end.get('node')}] "
                    f"{iface} is in network {iface.network}, but end[{first[0]}] {first[1]} is in "
                    f"network {first[1].network}: both ends of a link must be in one network "
                    f"(same network address and prefix length)")
    return messages


def check_interface_unique(data):
    """[interface-unique] No interface name is used twice on the same node.

    The names on each node (a VTEP, router or host namespace) come from:
      - each link end: end/interface on end/node
      - each tenant's bridge and vxlan-interface: on every VTEP that has at least one
        host of that tenant (host/vtep)
      - each host's vtep-port: on host/vtep
      - each OVS bridge name: on every VTEP that has at least one host of the bridge's tenant
      - each host's interface: on the host's own node (its name)
    Each duplicate (node, name) is reported once, listing where each use comes from.
    """
    uses = {}                                                 # (node, name) -> list of sources

    def use(node, name, source):
        if node is None or name is None:                      # cannot happen after YANG (mandatory)
            return
        uses.setdefault((node, name), []).append(source)

    for link in _links(data):
        for end in _ends(link):
            use(end.get("node"), end.get("interface"),
                f"underlay/link[{link.get('name')}]/end[{end.get('node')}]/interface")

    tenant_vteps = {}                                         # tenant name -> its VTEPs, intent order
    for tenant in _tenants(data):
        vteps = tenant_vteps.setdefault(tenant.get("name"), [])
        for host in _hosts(tenant):
            if host.get("vtep") is not None and host.get("vtep") not in vteps:
                vteps.append(host.get("vtep"))

    for tenant in _tenants(data):
        where = f"tenants/tenant[{tenant.get('name')}]"
        for vtep in tenant_vteps.get(tenant.get("name"), []):
            use(vtep, tenant.get("bridge"), f"{where}/bridge")
            use(vtep, tenant.get("vxlan-interface"), f"{where}/vxlan-interface")
        for host in _hosts(tenant):
            use(host.get("vtep"), host.get("vtep-port"),
                f"{where}/host[{host.get('name')}]/vtep-port")
            use(host.get("name"), host.get("interface"),
                f"{where}/host[{host.get('name')}]/interface")

    for bridge in [_as_dict(b) for b in _as_list(_as_dict(data.get("ovs")).get("bridge"))]:
        for vtep in tenant_vteps.get(bridge.get("tenant"), []):
            use(vtep, bridge.get("name"),
                f"ovs/bridge[{bridge.get('name')}] (tenant {bridge.get('tenant')})")

    messages = []
    for (node, name), sources in uses.items():
        if len(sources) > 1:
            messages.append(
                f"[interface-unique] interface name {name} is used {len(sources)} times on node "
                f"{node}: {'; '.join(sources)}")
    return messages


# All rules, in the order they run. Add a new rule here and give it its own rule id.
RULES = [check_host_subnet, check_underlay_not_in_tenant, check_peering_symmetric,
         check_tenant_vni_allowed, check_paths_separate, check_link_same_subnet,
         check_interface_unique, check_ipv6_in_block]


def semantic_check(data):
    """Run every rule on YANG-valid intent data. Returns a list of messages (empty = OK)."""
    messages = []
    for rule in RULES:
        messages.extend(rule(data))
    return messages


def main(argv=None):
    parser = argparse.ArgumentParser(description="Semantic checks on a Teras Hub intent file.")
    parser.add_argument("intent", nargs="?", default=DEFAULT_INTENT, help="intent YAML file")
    args = parser.parse_args(argv)                            # bad arguments: argparse exits 2

    if not os.path.isfile(args.intent):
        print(f"ERROR: intent file not found: {args.intent}", file=sys.stderr)
        return 2

    try:
        data = load_yaml(args.intent)
    except IntentError as e:                                  # broken YAML or duplicate key
        print(f"{args.intent}: {e}")
        print(f"SEMANTIC FAIL: {args.intent}")
        return 1

    messages = semantic_check(data)
    for m in messages:
        print(m)
    if messages:
        print(f"SEMANTIC FAIL: {args.intent} ({len(messages)} problem(s))")
        return 1
    print(f"SEMANTIC OK: {args.intent}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

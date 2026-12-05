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

Rules implemented (plan section 4.3, "Rules YANG cannot easily express"):
    [host-subnet]             all hosts in one tenant are in one network (address/prefix-length),
                              and no host uses the network or broadcast address of that network
    [underlay-not-in-tenant]  no VTEP address (underlay/vtep/address) is inside a tenant network
    [peering-symmetric]       if VTEP A accepts VXLAN from VTEP B, B also accepts it from A
    [tenant-vni-allowed]      every tenant's VNI is in access-policy/allowed-vni
Not implemented: "R1 and R2 really are separate paths" needs links/next hops the intent
does not hold yet (see c1/README.md).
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


def _tenants(data):
    """All tenant entries (tenants/tenant), as mappings."""
    return [_as_dict(t) for t in _as_list(_as_dict(data.get("tenants")).get("tenant"))]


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


def check_host_subnet(data):
    """[host-subnet] All hosts in one tenant are in one network, on a usable address.

    A host's network comes from address/prefix-length (10.62.10.11/24 -> 10.62.10.0/24).
    The first host of a tenant sets the tenant's network; every other host must give the
    same network (same network address and same prefix length).
    A host must not use the network address (first) or broadcast address (last) of its
    network. This part is checked only for prefix lengths up to 30: for /31 and /32 the
    meaning is still an open question to the owner, so they are not checked yet.
    """
    messages = []
    for tenant in _tenants(data):
        first = None                                          # (host name, interface) of the first host
        for host in [_as_dict(h) for h in _as_list(tenant.get("host"))]:
            iface = _host_interface(host)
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
            net = iface.network
            if net.prefixlen <= 30 and iface.ip == net.network_address:
                messages.append(
                    f"[host-subnet] {where} {iface} uses the network address of {net}")
            if net.prefixlen <= 30 and iface.ip == net.broadcast_address:
                messages.append(
                    f"[host-subnet] {where} {iface} uses the broadcast address of {net}")
    return messages


def check_underlay_not_in_tenant(data):
    """[underlay-not-in-tenant] No VTEP address is inside any tenant network.

    "Underlay addresses" = the underlay/vtep/address values (the only underlay addresses
    the intent holds). A tenant network = each host's address/prefix-length network,
    for every host of every tenant. Each (VTEP, tenant, network) is reported once.
    """
    messages = []
    reported = set()                                          # (vtep name, tenant name, network)
    vteps = [_as_dict(v) for v in _as_list(_as_dict(data.get("underlay")).get("vtep"))]
    for vtep in vteps:
        try:
            vtep_ip = ipaddress.IPv4Address(vtep.get("address"))
        except ValueError:                                    # cannot happen after YANG
            continue
        for tenant in _tenants(data):
            for host in [_as_dict(h) for h in _as_list(tenant.get("host"))]:
                iface = _host_interface(host)
                if iface is None or vtep_ip not in iface.network:
                    continue
                key = (vtep.get("name"), tenant.get("name"), iface.network)
                if key in reported:
                    continue
                reported.add(key)
                messages.append(
                    f"[underlay-not-in-tenant] underlay/vtep[{vtep.get('name')}] address "
                    f"{vtep_ip} is inside tenants/tenant[{tenant.get('name')}] network "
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


# All rules, in the order they run. Add a new rule here and give it its own rule id.
RULES = [check_host_subnet, check_underlay_not_in_tenant, check_peering_symmetric,
         check_tenant_vni_allowed]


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

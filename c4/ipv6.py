"""C4 M10a: one text form for IPv6 addresses, used by RENDER (from the intent) and by PLAN's live read (from ip -j).

PLAN compares addresses as text, so both sides must spell an IPv6 address the same way. The intent may write it in
upper case or unshortened (c1/tests/good-ipv6-text-forms.yaml), and the kernel prints RFC 5952 form, which differs
from Python's "compressed" form in one case (a single zero group: the kernel keeps ":0:", Python writes "::"). So both
sides go through this function: Python's compressed form, which is lower case.
IPv4 addresses are not passed through it: their text is compared exactly as before M10a.
"""
import ipaddress


def canonical(address, prefix_length):
    """"fd00:4962:10::11", 64 -> "fd00:4962:10::11/64" (lower case, compressed; the host address, not the network)."""
    iface = ipaddress.IPv6Interface(f"{address}/{int(prefix_length)}")
    return f"{iface.ip.compressed}/{iface.network.prefixlen}"

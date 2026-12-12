#!/usr/bin/env python3
"""C4 M10a helper for test_ipv6_tenants.sh and test_isolation.sh: print every tenant host of the intent, one per line:

    <tenant> <host namespace> <interface> <IPv4 address> <IPv6 address or ->

IPv6 is in c4/ipv6.py's text form, without the prefix length. Reads the intent with C1's loader (duplicate keys
rejected); does not validate it (VERIFY's CHECK did). Writes nothing.
Usage (from the repo root): python3 c4/tests/tenant_hosts.py [INTENT]   (default: $INTENT or c1/intent/teras-hub.yaml)
Exit 0, or 2 if the intent cannot be read.
"""
import os
import sys

sys.dont_write_bytecode = True
REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(REPO, "c4"))
sys.path.insert(0, os.path.join(REPO, "c1"))

import constants as K                         # noqa: E402
import ipv6 as IPV6                           # noqa: E402
from validate import IntentError, load_yaml   # noqa: E402

path = sys.argv[1] if len(sys.argv) > 1 else os.environ.get("INTENT") or K.DEFAULT_INTENT
try:
    data = load_yaml(os.path.join(REPO, path) if not os.path.isabs(path) else path)
except (IntentError, OSError) as e:
    print(f"tenant_hosts.py: cannot read {path}: {e}", file=sys.stderr)
    sys.exit(2)
for t in (data.get("tenants") or {}).get("tenant") or []:
    for h in t.get("host") or []:
        v6 = "-"
        if h.get("ipv6-address") is not None:
            v6 = IPV6.canonical(h["ipv6-address"], h.get("ipv6-prefix-length", K.IPV6_DEFAULT_PREFIX_LENGTH)).split("/")[0]
        print(t["name"], h["name"], h["interface"], h["address"], v6)

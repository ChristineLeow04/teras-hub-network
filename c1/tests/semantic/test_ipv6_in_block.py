#!/usr/bin/env python3
"""C1 M9a: [ipv6-in-block] in c1/semantic_check.py, tested on data (not on a file).

YANG's group-ipv6 pattern rejects an IPv6 address outside fd00:4962::/32 before semantic_check.py runs, so
no YANG-valid file can reach this rule with libyang 2. The rule exists in case a libyang version does not
apply the pattern (libyang 3 did not apply our pattern to group-ipv4 while it was based on
ipv4-address-no-zone). This test calls check_ipv6_in_block() on a small intent with one host.
One PASS/FAIL line per case. Exit 0 only if every case behaves as expected. Writes nothing.
Run from the repo root: python3 c1/tests/semantic/test_ipv6_in_block.py
"""
import os
import sys

sys.dont_write_bytecode = True                                # write no __pycache__ into the repo
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))   # c1/
from semantic_check import check_ipv6_in_block                # noqa: E402

CASES = [   # (ipv6-address, rejected?, why)
    ("fd00:4962:10::11", False, "inside the block, short form"),
    ("FD00:4962:10::11", False, "inside the block, upper case"),
    ("fd00:4962:0010:0000:0000:0000:0000:0011", False, "inside the block, not shortened"),
    ("fd00:4962:ffff:ffff:ffff:ffff:ffff:ffff", False, "last address of the block"),
    ("fd00:4963:10::11", True, "next /32"),
    ("fd00:4961:ffff:ffff:ffff:ffff:ffff:ffff", True, "last address before the block"),
    ("2001:db8::11", True, "documentation prefix"),
    ("fd00::4962:10:11", True, "4962 in another group (fd00:0:0:0:0:4962:10:11)"),
    ("::ffff:10.62.10.11", True, "IPv4-mapped address"),
    ("fd00:4962:10::11%st-a0", True, "inside the block but with a zone (YANG's pattern rejects it too)"),
    ("not-an-address", True, "not an IPv6 address"),
    (None, False, "no ipv6-address (IPv6 is optional)"),
]

failed = 0
for text, rejected, why in CASES:
    host = {"name": "startup-a"}
    if text is not None:
        host["ipv6-address"] = text
    messages = check_ipv6_in_block({"tenants": {"tenant": [{"name": "startup", "host": [host]}]}})
    good = bool(messages) == rejected and all(m.startswith("[ipv6-in-block] ") for m in messages)
    failed += 0 if good else 1
    print(f"{'PASS' if good else 'FAIL'} {text!s:42} {'rejected' if rejected else 'accepted'} expected ({why}); "
          f"got: {messages or 'no message'}")

print(f"test_ipv6_in_block: PASS {len(CASES) - failed} / FAIL {failed}")
sys.exit(1 if failed else 0)

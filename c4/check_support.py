#!/usr/bin/env python3
"""C4 CHECK step 3: rules of the pipeline itself, after the C1 gate (YANG, semantic) has passed.

The intent can be valid for C1 and still ask for something the pipeline does not support yet:
    [openflow-only]  access-policy/implementation must be openflow (the YANG default). C3 Way 2 (OpenFlow) is
                     the chosen implementation (ADR-003); nftables is refused until the lecturer answers plan
                     section 11 Q3 (design Q7). PLAN refuses it too, from apply.env.
Reads only the intent file. Usage: python3 c4/check_support.py INTENT
Exit codes: 0 = supported, 1 = refused, 2 = could not run.
"""
import os
import sys

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "c1"))

from validate import IntentError, load_yaml   # noqa: E402  (c1/validate.py)


def problems(data):
    impl = data.get("access-policy", {}).get("implementation", "openflow")
    if impl != "openflow":
        return [f"C4 RULE [openflow-only]: access-policy/implementation is {impl}: only openflow (C3 Way 2) is "
                f"supported until the lecturer answers (design Q7)"]
    return []


def main(argv):
    if len(argv) != 1:
        print("usage: python3 c4/check_support.py INTENT", file=sys.stderr)
        return 2
    try:
        data = load_yaml(argv[0])
    except (OSError, IntentError) as e:
        print(f"ERROR: {e}")
        return 2
    found = problems(data)
    for p in found:
        print(p)
    if found:
        return 1
    print(f"SUPPORTED: {argv[0]}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

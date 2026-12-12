#!/usr/bin/env python3
"""C4 stage 5, VERIFY: is the live network what the intent says, and does it behave? (c4/DESIGN.md section 7)

Usage (inside the network container teras-c4, from the repo root; c4/run.sh verify runs CHECK and RENDER first, under
the pipeline lock):
    python3 c4/verify.py [BUILD_DIR]

Checks, in this order (design Q19: the tests first, PLAN last, so leftovers fail VERIFY):
    1. Policy        sh c3/tests/test_policy.sh                 "PASS: 7" and "FAIL: 0"
                     (with POLICY_ENV=<BUILD_DIR>/policy.env once C3_POLICY_ENV_SUPPORTED is True)
    2. Topology      sh c2/tests/test_topology.sh               every check passes, except exactly the two C3 Way 2
                     failures "vtep-a: va-iot0 belongs to br-iot" and "vtep-b: vb-iot0 belongs to br-iot", shown as
                     KNOWN-FAIL (c4/proposals/c2-iot-bridge-parameter.diff); any other failure fails (design Q18)
    3. Underlay      sh c2/tests/check_underlay_health.sh       4 "[HEALTHY]" and exit 0
    4. Fail mode     ovs-vsctl get-fail-mode ovs-iot, each VTEP "secure"
    5. Controller    ovs-vsctl get-controller ovs-iot, each VTEP empty (ADR-003)
    6. OVS running   ovs-appctl -t ovs-vswitchd version, each VTEP answers
    7. IPv6 DAD      M10a: wait (up to constants.DAD_WAIT_SECONDS) until no IPv6 address in the intent's namespaces is
                     "tentative" (ip -n NS -6 -j addr show); "dadfailed" fails at once. No nodad (DaoPhang 2026-12-12):
                     APPLY writes IPv6 addresses like C2 writes IPv4, and VERIFY waits here before the IPv6 pings.
    8. IPv6 tenants  M10a: sh c4/tests/test_ipv6_tenants.sh     "SUMMARY: PASS n / FAIL 0", n > 0, exit 0
    9. Isolation     M10a: sh c4/tests/test_isolation.sh        "SUMMARY: PASS n / FAIL 0", n > 0, exit 0 (IPv4 and
                     IPv6: the echo replies on the shared addresses come from the own tenant's host, by MAC)
   10. State (last)  PLAN (plan.make_plan): 0 changes and 0 unexpected (design N7, P1). VERIFY's PLAN writes no
                     plan.json, so it never replaces a plan saved for apply --reviewed.
Every command and its output is printed. Writes nothing to the network except test_policy.sh's short-lived test
devices (rogue in r2, badvni in vtep-a, which it deletes).

Exit codes (c4/run.sh): 0 = every check passed (KNOWN-FAIL counts as passed); 1 = a check failed;
2 = could not run (missing build files, lock busy, a crash).
"""
import json
import os
import re
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)

import constants as K                  # noqa: E402
import lock as LK                      # noqa: E402
import plan as P                       # noqa: E402

KNOWN_FAILS = ("vtep-a: va-iot0 belongs to br-iot", "vtep-b: vb-iot0 belongs to br-iot")
KNOWN_FAIL_NOTE = "C3 Way 2 moves the IoT ports into ovs-iot; see c4/proposals/c2-iot-bridge-parameter.diff"
VTEPS = ("vtep-a", "vtep-b")
POLICY_PASS = 7


def sh(argv, env=None):
    """Run one check command from the repo root and print it with its output. Returns (exit code, output)."""
    shown = P.command_text(argv, env)
    print(f"  $ {shown}")
    p = subprocess.run(argv, cwd=REPO, env=dict(os.environ, **env) if env else None, capture_output=True, text=True)
    out = (p.stdout or "") + (p.stderr or "")
    for line in out.rstrip("\n").splitlines():
        print(f"    | {line}")
    print(f"    (exit={p.returncode})")
    return p.returncode, out


def check_policy(build):
    env = {"POLICY_ENV": os.path.join(REPO, build, "policy.env")} if K.C3_POLICY_ENV_SUPPORTED else None
    rc, out = sh(["sh", "c3/tests/test_policy.sh"], env)
    passed = re.search(r"^PASS: (\d+)$", out, re.M)
    failed = re.search(r"^FAIL: (\d+)$", out, re.M)
    p = int(passed.group(1)) if passed else None
    f = int(failed.group(1)) if failed else None
    ok = rc == 0 and p == POLICY_PASS and f == 0
    return ("PASS" if ok else "FAIL"), f"PASS: {p}, FAIL: {f}, exit {rc} (expected PASS: {POLICY_PASS}, FAIL: 0, exit 0)"


def check_topology():
    rc, out = sh(["sh", "c2/tests/test_topology.sh"],
                 {"IOT_BRIDGE_EXPECTED": "ovs-iot"})
    fails = re.findall(r"^\[FAIL\] (.*)$", out, re.M)
    passes = len(re.findall(r"^\[PASS\] ", out, re.M))
    other = [f for f in fails if f not in KNOWN_FAILS]
    if not fails and rc == 0:
        return "PASS", f"{passes} passed, 0 failed"
    if not other and sorted(fails) == sorted(KNOWN_FAILS):
        return "KNOWN-FAIL", (f"{passes} passed; the 2 expected failures: " + "; ".join(KNOWN_FAILS)
                              + f" ({KNOWN_FAIL_NOTE})")
    return "FAIL", f"{passes} passed, {len(fails)} failed; not expected: " + ("; ".join(other) or
                                                                            "a known failure is missing")


def check_underlay():
    rc, out = sh(["sh", "c2/tests/check_underlay_health.sh"])
    healthy = len(re.findall(r"^\[HEALTHY\] ", out, re.M))
    ok = rc == 0 and healthy == 4
    return ("PASS" if ok else "FAIL"), f"{healthy} [HEALTHY], exit {rc} (expected 4, exit 0)"


def ovs(vtep, *args):
    return sh(list(args), {"OVS_RUNDIR": K.OVS_RUNDIR.format(vtep=vtep)})


def check_fail_mode():
    got = {}
    for v in VTEPS:
        rc, out = ovs(v, "ovs-vsctl", K.OVS_VSCTL_TIMEOUT, "get-fail-mode", K.C3_OVS_BRIDGE)
        got[v] = out.strip() if rc == 0 else f"(exit {rc})"
    ok = all(x == "secure" for x in got.values())
    return ("PASS" if ok else "FAIL"), ", ".join(f"{v}: {x}" for v, x in got.items()) + " (expected secure)"


def check_controller():
    got = {}
    for v in VTEPS:
        rc, out = ovs(v, "ovs-vsctl", K.OVS_VSCTL_TIMEOUT, "get-controller", K.C3_OVS_BRIDGE)
        got[v] = (out.strip() or "none") if rc == 0 else f"(exit {rc})"
    ok = all(x == "none" for x in got.values())
    return ("PASS" if ok else "FAIL"), ", ".join(f"{v}: {x}" for v, x in got.items()) + " (expected none)"


def check_vswitchd():
    got = {}
    for v in VTEPS:
        rc, out = ovs(v, "ovs-appctl", "-t", "ovs-vswitchd", "version")
        got[v] = "answers" if rc == 0 and out.strip() else f"no answer (exit {rc})"
    ok = all(x == "answers" for x in got.values())
    return ("PASS" if ok else "FAIL"), ", ".join(f"{v}: {x}" for v, x in got.items())


def check_dad(build):
    """M10a: wait until DAD has finished on every IPv6 address in the intent's namespaces (read-only)."""
    with open(os.path.join(build, "desired-state.json")) as f:
        namespaces = json.load(f)["namespaces"]
    print(f"  $ ip -n <ns> -6 -j addr show   (each of the {len(namespaces)} namespaces, every 0.5 s, "
          f"up to {K.DAD_WAIT_SECONDS} s)")
    start = time.monotonic()
    while True:
        tentative, failed = [], []
        for ns in namespaces:
            p = subprocess.run(["ip", "-n", ns, "-6", "-j", "addr", "show"], capture_output=True, text=True)
            if p.returncode != 0:
                return "FAIL", f"ip -n {ns} -6 -j addr show exited {p.returncode}: {p.stderr.strip()}"
            for dev in json.loads(p.stdout or "[]"):
                for a in dev.get("addr_info", []):
                    where = f"{ns}/{dev['ifname']} {a['local']}/{a['prefixlen']}"
                    if a.get("dadfailed"):
                        failed.append(where)
                    elif a.get("tentative"):
                        tentative.append(where)
        waited = time.monotonic() - start
        if failed:
            return "FAIL", f"DAD failed (a duplicate address on the link): {'; '.join(failed)}"
        if not tentative:
            return "PASS", f"no tentative IPv6 address (waited {waited:.1f} s of at most {K.DAD_WAIT_SECONDS} s)"
        if waited >= K.DAD_WAIT_SECONDS:
            return "FAIL", (f"IPv6 DAD not finished after {K.DAD_WAIT_SECONDS} s; still tentative: "
                            + "; ".join(tentative))
        time.sleep(0.5)


def check_script(path):
    """M10a: one of C4's own check scripts; it ends with "SUMMARY: PASS n / FAIL m"."""
    rc, out = sh(["sh", path])
    m = re.search(r"^SUMMARY: PASS (\d+) / FAIL (\d+)$", out, re.M)
    if not m:
        return "FAIL", f"no SUMMARY line, exit {rc}"
    p, f = int(m.group(1)), int(m.group(2))
    ok = rc == 0 and p > 0 and f == 0
    return ("PASS" if ok else "FAIL"), f"PASS {p}, FAIL {f}, exit {rc} (expected PASS > 0, FAIL 0, exit 0)"


def check_state(build):
    print(f"  (PLAN, read-only; writes no plan.json)")
    rc, plan, record = P.make_plan(build)
    if rc == 2:
        return "FAIL", "PLAN could not run (exit 2)"
    if rc == 1:
        return "FAIL", "PLAN refused (reasons above)"
    n_changes, n_unexpected = len(record["actions"]), len(record["unexpected"])
    ok = n_changes == 0 and n_unexpected == 0
    return ("PASS" if ok else "FAIL"), (f"{n_changes} change(s), {n_unexpected} unexpected object(s) "
                                        f"(expected 0 and 0; {record['unchanged']} resources unchanged)")


def verify_main(argv):
    if len(argv) > 1:
        print("usage: python3 c4/verify.py [BUILD_DIR]", file=sys.stderr)
        return 2
    build = argv[0] if argv else K.BUILD_DIR
    for f in ("policy.env", "desired-state.json"):
        if not os.path.isfile(os.path.join(build, f)):
            print(f"VERIFY ERROR: {build}/{f} is missing: run RENDER first (exit 2, could not run)")
            return 2
    checks = (("1. Policy (C3)", lambda: check_policy(build)),
              ("2. Topology (C2)", check_topology),
              ("3. Underlay health (C2)", check_underlay),
              ("4. Fail mode secure, both VTEPs", check_fail_mode),
              ("5. No controller, both VTEPs", check_controller),
              ("6. ovs-vswitchd answers, both VTEPs", check_vswitchd),
              ("7. IPv6 DAD finished (wait)", lambda: check_dad(build)),
              ("8. IPv6 inside each tenant (C4)", lambda: check_script("c4/tests/test_ipv6_tenants.sh")),
              ("9. Tenant isolation by MAC, IPv4 and IPv6 (C4)", lambda: check_script("c4/tests/test_isolation.sh")),
              ("10. State: PLAN empty (last)", lambda: check_state(build)))
    results = []
    print(f"-- VERIFY: the live network against {build}/ ({len(checks)} checks, PLAN last)")
    for name, fn in checks:
        print()
        print(f"## {name}")
        result, detail = fn()
        print(f"  {result} {name}: {detail}")
        results.append((name, result, detail))
    print()
    print("VERIFY summary:")
    for name, result, detail in results:
        print(f"  {result:<10} {name}: {detail}")
    failed = [r for r in results if r[1] == "FAIL"]
    known = [r for r in results if r[1] == "KNOWN-FAIL"]
    if failed:
        print(f"VERIFY FAILED (exit 1): {len(failed)} of {len(results)} check(s) failed.")
        return 1
    print(f"VERIFY OK (exit 0): {len(results)} checks passed" + (f" ({len(known)} with KNOWN-FAIL)" if known else "")
          + ".")
    return 0


def main(argv):
    lock = None
    if not LK.held():
        lock = LK.take()
        if lock is None:
            print(f"VERIFY ERROR: {LK.BUSY}")
            return 2
    try:
        return verify_main(argv)
    finally:
        if lock is not None:
            lock.close()


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except Exception:                                   # a bug, not a failed check: report "could not run"
        import traceback
        traceback.print_exc()
        print("VERIFY ERROR: unexpected failure (exit 2, could not run).")
        sys.exit(2)

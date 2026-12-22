# ADR-011: IPv6 Dual-Stack in Stages, With the VXLAN Tunnels Over IPv6 Last

- Status: Accepted (group agreed 2026-12-22). Stage 1 done (C3); stage 2 done (C2 d042101, intent PR #14);
  stages 3–4 (IPv6 underlay, tunnels over IPv6) are future work after the submission.
- Date: 2026-12-13 (updated 2026-12-22)
- Component: all parts (extra record)
- Owner: huiminn7

## Context

The brief gives every group an IPv6 block. Ours is `fd00:4962::/32` (4962 = the lowest matric number in the
group). The address plan is in `docs/design.md` §11:

| Object | IPv4 | IPv6 |
|---|---|---|
| VTEP loopbacks | `10.62.255.1`, `.2` | `fd00:4962:ff::1`, `::2` /128 |
| Underlay links | `10.62.0.0/30` … `.12/30` | `fd00:4962:0:1::/64` … `:0:4::/64` |
| startup and research (shared) | `10.62.10.11`, `.12` | `fd00:4962:10::11`, `::12` /64 |
| building-iot | `10.62.30.11`, `.12` | `fd00:4962:30::11`, `::12` /64 |

Built so far (13 Dec): C1/C4 M10a puts startup and research IPv6 in the intent; C2 (`christine-c2-ipv6`) adds
those addresses; C5 (`c5-c6-monitoring-security`) measures startup IPv6 loss; C6 lists "IPv6 slips past
IPv4-only rules" as a high threat. building-iot has no IPv6, because C3's IoT policy dropped all IPv6, neighbour
discovery (ND) included.

## Options considered

| Option | What runs on IPv6 | For | Against |
|---|---|---|---|
| A. IPv4 only | Nothing | No work | The brief gives us an IPv6 block to use |
| B. startup and research only (built) | Two tenants | Done and tested | IoT, the tenant with the strictest policy, has no IPv6; C3's policy is never tested on IPv6 |
| C. All three tenants, underlay and VXLAN on IPv4 | Tenant hosts | Small change; no MTU change | Routers, VTEPs and tunnels stay IPv4: the network is dual-stack only inside the tenants |
| **D. Full: IPv6 underlay and VXLAN over IPv6 (chosen)** | Everything in C, plus loopbacks, links, routes and the tunnels | The whole network runs on both families; C3's guards are proven on IPv6 transport too | More work for C2 and C1/C4; VXLAN over IPv6 is 20 bytes bigger (MTU, below) |

## Decision

**Option D**, decided by huiminn7 on 2026-12-13, in stages, each tested before the next:

1. **C3 (row 5c):** IoT allows ICMPv6, including ND (types 133–136, which do ARP's job for IPv4), and the same
   TCP ports as IPv4 (554), in both ways; Way 2 stays stateful. The VTEP guard gets an IPv6 rule: while
   `VTEP_A_IP6`/`VTEP_B_IP6` are unset it drops all VXLAN over IPv6; once set, it accepts only the peer's.
   C4's comparison copies (`c4/constants.py`, `render.py`) change in the same merge.
2. **IoT IPv6 addresses:** C1 intent + C2 bootstrap, like startup and research.
3. **Underlay IPv6 (C2 + C1/C4 M10b):** loopbacks, links, routes with the same metrics (r1 100, r2 200), forwarding.
4. **Tunnels over IPv6 (C2 + C1/C4):** `vxlan ... local fd00:4962:ff::1 remote fd00:4962:ff::2`; C3's
   `VTEP_*_IP6` come from the intent.
5. **C5** measures loss over both families. **C6** uses C3's IPv6 tests as the check for its IPv6 threat.

**MTU (open, C2 decides):** VXLAN over IPv4 adds 50 bytes; over IPv6, 70. Measured on the prototype with the
tenant MTU left at 1450: a full 1450-byte packet with DF set does not get through; 1430 does. Choose tenant MTU
1430, or underlay link MTU 1520.

## Evidence

Run on 2026-12-13 in separate test containers on a combined copy of `c1-c4` (ac5ca52) + `christine-c2-ipv6`
(7669948) + `c5-c6-monitoring-security` (3d15068) + the C3 change. IoT IPv6 addresses were added by hand, as
stage 2 will do. Steps 3–4 were a test-only prototype script, not C2's code.

- IPv4 policy test (`test_policy.sh`, read by C4 VERIFY): 7/7 in every case.
- New `c3/tests/test_policy_ipv6.sh` (10 checks): 10/10 with Way 1, Way 2 stateless and Way 2 stateful, with
  tunnels on IPv4 and on IPv6. With C3's previous rules: 6/10 in both cases.
- Tunnels over IPv6: tenant traffic seen on r1 as VXLAN over IPv6, none over IPv4; unknown VNI 9999 sent over
  IPv6 is dropped; VXLAN over IPv6 from r1 (not the peer) is dropped.
- Source-port-554 attack over IPv4 and IPv6: blocked by stateful Way 2.
- C4 on the combined copy: without updating C4's copies of C3's rules, VERIFY fails check 10 (16 C3 objects
  planned for deletion) and `test_render_matches_c3` fails 4/5. With the update: VERIFY 10/10, DRIFT none,
  `test_render_matches_c3` 5/5.
- Stages 1 and 2 (C2 part) on `main` (d042101, 2026-12-22): `c3/evidence/policy-ipv6-way2.txt`. A fresh
  container from the pipeline image (`teras-hub-runner:1`), with C2's scripts (which now give the IoT hosts their
  IPv6 addresses; nothing added by hand) and Way 2 stateful: `test_policy.sh` 7/7, `test_policy_ipv6.sh` 10/10, and
  the ND and `tcp6` 554 flows counting packets.
- Stage 2 (intent) on `main` (PR #14, 2026-12-22): the intent lists the IoT IPv6 addresses, and
  `c4/evidence/pipeline-verify.txt` shows VERIFY 11/11, with PLAN empty last (0 changes, 153 resources).

## Consequences

- Cost: C3 two apply scripts and one test; C4 two files in step 1, then intent/YANG for VTEP IPv6 and M10b;
  C2 the underlay and tunnels plus the MTU choice; C5/C6 IPv6 checks. Every part needs new evidence.
- During the move both families keep working: the IPv4 tests stay unchanged, so C4 VERIFY keeps reading
  "PASS: 7".
- **We would change this decision (stop at option C) if:** the IPv6 underlay or the tunnels over IPv6 cannot pass
  the same tests as IPv4 (C3 IPv6 policy test 10/10, C4 VERIFY all checks); the MTU change breaks tenant traffic that we
  cannot fix; or the lecturer says tenant IPv6 is enough.

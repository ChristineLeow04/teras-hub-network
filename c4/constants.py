"""C4 constants: values the pipeline needs that are NOT in the intent.

The intent (c1/intent/teras-hub.yaml) is the single source of truth for everything it names. The
values below are fixed by how C2's and C3's scripts build the network, so they live here, in one
place, with the line they come from. If C2 or C3 change one, change it here too.
(Design review 2026-12-06: "non-intent values go in one constants file in c4/".)
Design Q10 (decided): they stay here, with no schema change for now (c4/DESIGN.md, docs/render-mapping.md section 4).
"""

# --- C2 (c2/setup_underlay.sh, c2/setup_overlays.sh) ---------------------------------------
VTEP_PREFIX_LEN = 32                 # VTEP loopback "10.62.255.1/32 dev lo" (setup_underlay.sh:54-55);
                                     # also the prefix length of every VTEP route destination (:58-69)
ROUTER_IP_FORWARD = 1                # "sysctl -qw net.ipv4.ip_forward=1" on r1 and r2 (setup_underlay.sh:50-51)

# --- C3 policy file (c3/policy.env) ---------------------------------------------------------
# The keys RENDER writes into c4/build/policy.env, in C3's order. ARP and ICMP are always
# allowed by C3's rules, so they have no key (the intent must still list them; YANG checks that).
POLICY_ENV_KEYS = (
    "VTEP_A_IP", "VTEP_B_IP", "ALLOWED_VNIS",
    "IOT_BRIDGE", "IOT_PORT_A", "IOT_PORT_B", "IOT_ALLOWED_TCP_PORTS",
)
POLICY_ENV_VTEPS = 2                 # policy.env has keys for exactly two VTEPs (*_A, *_B)
POLICY_ENV_RESTRICTED_TENANTS = 1    # ... and for exactly one restricted tenant (IOT_*)

# --- C3 Way 1 / underlay rules (c3/way1-nftables/apply.sh; used by both ways) ----------------
NFT_UNDERLAY_FAMILY = "inet"         # "table inet c3_underlay" (way1-nftables/apply.sh:27-29)
NFT_UNDERLAY_TABLE = "c3_underlay"
NFT_IOT_FAMILY = "netdev"            # Way 1 only: "table netdev c3_iot" (way1-nftables/apply.sh:48-50)
NFT_IOT_TABLE = "c3_iot"

# --- C3 Way 2 (c3/way2-openflow/apply.sh) ---------------------------------------------------
OVS_RUNDIR = "/var/run/c3-ovs/{vtep}"   # one OVS instance per VTEP (apply.sh:62); also OVS_DBDIR, OVS_LOGDIR
OVS_DATAPATH_TYPE = "netdev"            # userspace datapath, no OVS kernel module (apply.sh:78)
OVS_CONTROLLER = None                   # "del-controller ovs-iot" (apply.sh:79): no controller
OPENFLOW_VERSION = "OpenFlow13"         # "ovs-ofctl -O OpenFlow13" (apply.sh:90)
IOT_HOST_TX_CHECKSUM = "off"            # "ethtool -K <host>0 tx off" on the IoT hosts (apply.sh:89)

OVS_VSCTL_TIMEOUT = "--timeout=2"       # as c3/way2-openflow/remove.sh:8 uses it
OVS_DATAPATH_DEVICE = "ovs-netdev"      # tun device the userspace datapath creates in each VTEP namespace, next
                                        # to one tun device per bridge (seen in teras-c4, M3 step 0); not tracked
NFT_UNDERLAY_CHAIN = "input"            # "chain input { type filter hook input priority 0; policy accept; }"
NFT_UNDERLAY_CHAIN_SPEC = {"type": "filter", "hook": "input", "prio": 0, "policy": "accept"}   # way1:30-31
NFT_PEER_COMMENT = "c3: VXLAN from unknown VTEP"   # way1-nftables/apply.sh:33
NFT_V6_OFF_COMMENT = "c3: VXLAN over IPv6 not in use"   # way1-nftables/apply.sh:19,34 (vxlan6_rule, VTEP_*_IP6 unset)
                                                        # ADR-011 stage 1; render._vteps() refuses VTEP IPv6 until M10b
# The VTEP underlay address fields render._vteps() checks for an IPv6 value (with accept-vxlan-from), by exact name.
# "address" is the only one in the YANG today (group-ipv4, teras-hub-intent.yang:153-158); "ipv6-address" is the name
# the host list uses for IPv6 (:341), kept here for M9b. If M9b names the VTEP's IPv6 leaf differently, add it here.
VTEP_ADDRESS_FIELDS = ("address", "ipv6-address")
NFT_VNI_COMMENT = "c3: unknown VNI"                # way1-nftables/apply.sh:37
NFT_VNI_PAYLOAD = {"base": "th", "offset": 96, "len": 24}   # "@th,96,24" (way1:35-37)

# Values C3's scripts hard-code. PLAN refuses an intent that differs: "not supported by C3's apply.sh;
# needs a C3 change" (design Q1).
C3_VXLAN_DSTPORT = 4789                 # "udp dport 4789" (way1-nftables/apply.sh:19,33,37)
C3_OVS_BRIDGE = "ovs-iot"               # way2-openflow/apply.sh:78-90, remove.sh:8
C3_IOT_VXLAN = "vx-iot"                 # way2-openflow/apply.sh:80, remove.sh:9, way1-nftables/apply.sh:65
C3_IOT_HOSTS = {"vtep-a": "iot-a", "vtep-b": "iot-b"}   # "host=$( [ $ns = vtep-a ] && echo iot-a || echo iot-b )" (way2:88)
C3_IOT_HOST_INTERFACE = "{host}0"       # "ethtool -K ${host}0 tx off" (way2:89)

# C3's flow table (c3/way2-openflow/apply.sh:23-57), copied for COMPARISON ONLY (design N1): RENDER writes
# c4/build/ovs-iot.flows from it, PLAN compares the switch with that file, APPLY never writes from it.
# {port} is each IOT_ALLOWED_TCP_PORTS value, in policy.env order. If C3 changes apply.sh, change these too:
# c4/tests/test_render_matches_c3.sh fails until they agree.
C3_FLOWS_STATEFUL = (                   # STATEFUL=1 (apply.sh:25-43; ADR-011 stage 1: ND, IPv6 too)
    ("table=0,priority=110,icmp6,icmp_type=133,actions=NORMAL",   # IPv6 neighbour discovery, before ct
     "table=0,priority=110,icmp6,icmp_type=134,actions=NORMAL",
     "table=0,priority=110,icmp6,icmp_type=135,actions=NORMAL",
     "table=0,priority=110,icmp6,icmp_type=136,actions=NORMAL",
     "table=0,priority=100,ip,actions=ct(table=1)",
     "table=0,priority=100,ipv6,actions=ct(table=1)",
     "table=0,priority=10,arp,actions=NORMAL",
     "table=0,priority=0,actions=drop",
     "table=1,priority=100,ct_state=+trk+est,actions=NORMAL",
     "table=1,priority=100,ct_state=+trk+rel,actions=NORMAL",
     "table=1,priority=90,ct_state=+trk+new,icmp,actions=ct(commit),NORMAL",
     "table=1,priority=90,ct_state=+trk+new,icmp6,actions=ct(commit),NORMAL"),
    ("table=1,priority=90,ct_state=+trk+new,tcp,tp_dst={port},actions=ct(commit),NORMAL",
     "table=1,priority=90,ct_state=+trk+new,tcp6,tp_dst={port},actions=ct(commit),NORMAL"),
    ("table=1,priority=0,actions=drop",),
)
C3_FLOWS_STATELESS = (                  # STATEFUL unset or 0 (apply.sh:44-57; ADR-011: IPv6 too)
    ("priority=300,arp,actions=NORMAL",
     "priority=300,icmp,actions=NORMAL",
     "priority=300,icmp6,actions=NORMAL"),
    ("priority=300,tcp,tp_dst={port},actions=NORMAL",
     "priority=300,tcp,tp_src={port},actions=NORMAL",
     "priority=300,tcp6,tp_dst={port},actions=NORMAL",
     "priority=300,tcp6,tp_src={port},actions=NORMAL"),
    ("priority=0,actions=drop",),
)

# Does C3's way2-openflow/apply.sh read POLICY_ENV (c4/proposals/c3-policy-env-override.diff)? True since C3 merged
# it (2c179df, set by 14024da): PLAN and APPLY pass c4/build/policy.env to C3's script, so a policy change is no longer
# refused (design P3, N3). c4/tests/test_render_matches_c3.sh fails if this and C3's apply.sh disagree.
C3_POLICY_ENV_SUPPORTED = True

# --- C2: values no intent field names --------------------------------------------------------
LOOPBACK = "lo"                          # "ip -n <ns> link set lo up" (setup_underlay.sh:17, setup_overlays.sh:29)
LOOPBACK_ADDRESS = "127.0.0.1/8"         # the kernel adds it to lo; expected in every namespace
LOOPBACK_ADDRESS6 = "::1/128"            # M10a: the kernel adds it to lo when IPv6 is on (it is in all 10 namespaces:
                                         # disable_ipv6=0, M10a step 0); expected in every namespace
IPV6_DEFAULT_PREFIX_LENGTH = 64          # the YANG default of tenants/tenant/host/ipv6-prefix-length
DAD_WAIT_SECONDS = 10                    # M10a: VERIFY waits up to this long until no IPv6 address is "tentative"
                                         # (DAD after a plain "ip addr replace" took 1991 ms in M10a step 0; no nodad,
                                         # DaoPhang 2026-12-12)
ROUTER_SYSCTL = "net.ipv4.ip_forward"    # with ROUTER_IP_FORWARD above

# --- C4 itself ------------------------------------------------------------------------------
BUILD_DIR = "c4/build"                  # RENDER writes only here (gitignored)
LOCK_PATH = "c4/build/.pipeline.lock"   # fcntl.flock, relative to the repo root (design Q27; moved from /run by
                                        # DaoPhang 2026-12-06 so the throwaway RENDER container sees it too)
LOCK_WAIT_SECONDS = 10                  # a writing stage waits this long for the lock, then exits 2 (could not run)
DEFAULT_INTENT = "c1/intent/teras-hub.yaml"   # APPLY runs only from this intent (committed-intent guard, design §2)

# C3's script, the one call APPLY makes for every C3-area change (design §6.3). It is run from the repo root, with
# STATEFUL from c4/build/apply.env (as c4/bootstrap.sh and C3's README run it: STATEFUL=1 sh c3/way2-openflow/apply.sh).
C3_APPLY_SCRIPT = "c3/way2-openflow/apply.sh"

# APPLY's write order for the C2 area (DaoPhang's M4 approval, design §6.1): PLAN gives each C2 action one of these
# steps, and plan.json lists the commands sorted by step (stable: the printed order within a step). C3's script runs
# once after every C2 command.
APPLY_STEPS = {
    "sysctl": 1,             # forwarding on the routers
    "bridge": 2,             # bridges before the VXLANs and ports that join them
    "vxlan": 3,              # VXLAN creates and re-creates ("link del" then the create commands, in one action)
    "link": 4,               # MTU, master, up
    "address-create": 5,     # new addresses before the routes that use them
    "address-delete": 6,     # old addresses only after the new ones are in place
    "route-create": 7,
    "route-update": 8,       # metric change: add the new route first, then delete the old one (design Q6)
    "route-delete": 9,
    "api-settings": 10,      # curveball (ADR-012): the API's settings, after the network (they touch no namespace)
}

# --- C4 network API (curveball: leaked API token, ADR-012; DaoPhang's decisions 2026-12-18) --------------------------
# RENDER writes the settings from the intent's api container; APPLY installs them where the running API reads them.
API_SETTINGS_RENDERED = "api-settings.json"            # inside BUILD_DIR, written by RENDER
API_DIR = "c4/build/api"                               # the running API's files (gitignored with c4/build)
API_SETTINGS_LIVE = "c4/build/api/settings.json"       # installed by APPLY, read by the API on every request
API_TOKENS = "c4/build/api/tokens.json"                # token ID -> SHA-256 of its secret part, client, role, times
API_AUDIT_LOG = "c4/build/api/audit.log"               # one JSON line per request (token ID, never the token)
API_SERVER_LOG = "c4/build/api/server.log"             # the server's own start/stop messages
API_APPROVED_DIR = "c4/build/approved"                 # bash c4/pipeline.sh approve copies the committed intent here
API_APPROVED_MANIFEST = "c4/build/approved/approved.json"
API_APPROVED_PATHS = ("c1/intent", "c1/yang")          # what approve copies: the folders INTENT_CLEAN covers
API_HOST = "127.0.0.1"                                 # inside teras-c4 only (--network none, ADR-004)
API_PORT = 8470
API_ROLE_STAGES = {                                    # what each role's token may run (docs/design.md section 11)
    "viewer": ("plan", "verify", "drift"),
    "netops": ("plan", "verify", "drift", "apply"),
}
API_MIN_SECRET_LENGTH = 16                             # a shorter secret (or "change-me") disables that client
API_TOKEN_ID_HEX = 12                                  # token ID length; the YANG typedef token-id has the same form
API_STAGE_TIMEOUT_SECONDS = 900                        # longest a stage may run for one request (VERIFY is the slowest)

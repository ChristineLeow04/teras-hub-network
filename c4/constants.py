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
NFT_UNDERLAY_FAMILY = "inet"         # "table inet c3_underlay" (way1-nftables/apply.sh:17-19)
NFT_UNDERLAY_TABLE = "c3_underlay"
NFT_IOT_FAMILY = "netdev"            # Way 1 only: "table netdev c3_iot" (way1-nftables/apply.sh:37-39)
NFT_IOT_TABLE = "c3_iot"

# --- C3 Way 2 (c3/way2-openflow/apply.sh) ---------------------------------------------------
OVS_RUNDIR = "/var/run/c3-ovs/{vtep}"   # one OVS instance per VTEP (apply.sh:49); also OVS_DBDIR, OVS_LOGDIR
OVS_DATAPATH_TYPE = "netdev"            # userspace datapath, no OVS kernel module (apply.sh:65)
OVS_CONTROLLER = None                   # "del-controller ovs-iot" (apply.sh:66): no controller
OPENFLOW_VERSION = "OpenFlow13"         # "ovs-ofctl -O OpenFlow13" (apply.sh:77)
IOT_HOST_TX_CHECKSUM = "off"            # "ethtool -K <host>0 tx off" on the IoT hosts (apply.sh:76)

# --- C4 itself ------------------------------------------------------------------------------
BUILD_DIR = "c4/build"                  # RENDER writes only here (gitignored)

#!/bin/sh
# C4 M3 step 0 probes: how an nft -f batch behaves, in a THROWAWAY namespace (c4-probe) with a throwaway
# table (inet c4_probe). The real tables (inet c3_underlay in vtep-a/vtep-b) are never touched.
#   (a) Is an nft -f batch all-or-nothing? Each batch below adds objects and then fails on its last line;
#       afterwards the listing shows whether the first lines were applied.
#   (b) Does "flush table" keep a chain that the rewrite does not mention? (C3's batch shape:
#       add table + flush table + table { chain input {...} }, c3/way1-nftables/apply.sh:16-28.)
# Run inside the network container from the repo root: docker exec teras-c4 sh c4/tests/probe_nft_batch.sh
# Every command is printed ("+ ...") before it runs, with its exit code after it.
# Writes only the batch files in /tmp inside the container (removed at the end) and the c4-probe namespace.
set -u
NS=c4-probe
cmd() { echo "+ $*"; "$@"; echo "  (exit=$?)"; }
batch() {  # batch <file> <lines...>: write a batch file and show it
    f=$1; shift
    printf '%s\n' "$@" > "$f"
    echo "  batch $f:"; sed 's/^/  | /' "$f"
}

if ip netns list | grep -q "^$NS\b"; then echo "STOP: namespace $NS already exists"; exit 2; fi
cmd ip netns add "$NS"
cmd ip netns exec "$NS" nft list tables

echo
echo "## (a1) last line fails: a rule in a chain that does not exist"
batch /tmp/c4-a1.nft \
    'add table inet c4_probe' \
    'add chain inet c4_probe input { type filter hook input priority 0; policy accept; }' \
    'add rule inet c4_probe input udp dport 4789 counter drop comment "first"' \
    'add rule inet c4_probe nosuchchain counter drop'
cmd ip netns exec "$NS" nft -f /tmp/c4-a1.nft
echo "  tables after (empty = nothing from the batch was applied):"
cmd ip netns exec "$NS" nft list tables

echo
echo "## (a2) last line fails: delete a table that does not exist"
batch /tmp/c4-a2.nft \
    'add table inet c4_probe' \
    'add chain inet c4_probe input { type filter hook input priority 0; policy accept; }' \
    'add rule inet c4_probe input udp dport 4789 counter drop comment "first"' \
    'delete table inet c4_probe_missing'
cmd ip netns exec "$NS" nft -f /tmp/c4-a2.nft
echo "  tables after (empty = nothing from the batch was applied):"
cmd ip netns exec "$NS" nft list tables

echo
echo "## Setup for (a3) and (b): a table with chain input (one rule) and an extra chain (one rule)"
batch /tmp/c4-setup.nft \
    'add table inet c4_probe' \
    'table inet c4_probe {' \
    '    chain input {' \
    '        type filter hook input priority 0; policy accept;' \
    '        udp dport 4789 ip saddr != 10.62.255.2 counter drop comment "old rule"' \
    '    }' \
    '    chain extra {' \
    '        udp dport 9999 counter drop comment "extra chain rule"' \
    '    }' \
    '}'
cmd ip netns exec "$NS" nft -f /tmp/c4-setup.nft
cmd ip netns exec "$NS" nft -s list table inet c4_probe

echo
echo "## (a3) C3's batch shape (add table, flush table, rewrite) with a failing last line"
batch /tmp/c4-a3.nft \
    'add table inet c4_probe' \
    'flush table inet c4_probe' \
    'table inet c4_probe {' \
    '    chain input {' \
    '        type filter hook input priority 0; policy accept;' \
    '        udp dport 4789 ip saddr != 10.62.255.9 counter drop comment "new rule"' \
    '    }' \
    '}' \
    'delete table inet c4_probe_missing'
cmd ip netns exec "$NS" nft -f /tmp/c4-a3.nft
echo "  table after (\"old rule\" and the extra chain's rule still there = the flush was not applied):"
cmd ip netns exec "$NS" nft -s list table inet c4_probe

echo
echo "## (b) the same batch without the failing line: does flush table keep the extra chain?"
batch /tmp/c4-b.nft \
    'add table inet c4_probe' \
    'flush table inet c4_probe' \
    'table inet c4_probe {' \
    '    chain input {' \
    '        type filter hook input priority 0; policy accept;' \
    '        udp dport 4789 ip saddr != 10.62.255.9 counter drop comment "new rule"' \
    '    }' \
    '}'
cmd ip netns exec "$NS" nft -f /tmp/c4-b.nft
cmd ip netns exec "$NS" nft -s list table inet c4_probe

echo
echo "## Clean up"
cmd ip netns del "$NS"
cmd rm -f /tmp/c4-a1.nft /tmp/c4-a2.nft /tmp/c4-setup.nft /tmp/c4-a3.nft /tmp/c4-b.nft
echo "+ ip netns list | wc -l"
ip netns list | wc -l

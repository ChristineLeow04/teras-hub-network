#!/bin/sh
# Remove Way 1's tables from both VTEPs (back to C2's baseline).
for ns in vtep-a vtep-b; do
    ip netns exec "$ns" nft delete table inet c3_underlay 2>/dev/null || true
    ip netns exec "$ns" nft delete table netdev c3_iot 2>/dev/null || true
done
echo "Way 1 removed."

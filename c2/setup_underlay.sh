
#!/bin/sh
set -eu

echo "================================="
echo "Teras Hub - C2 Underlay Setup"
echo "================================="

# Group 1 address block: 10.62.0.0/16
# Member with lowest matric number: suffix 4962

# Create namespaces if they do not already exist.
for ns in vtep-a vtep-b r1 r2; do
    if ! ip netns list | grep -q "^${ns} "; then
        ip netns add "$ns"
    fi
    ip -n "$ns" link set lo up
done

# Create a veth link if it does not already exist.
create_link() {
    ns1="$1"
    if1="$2"
    addr1="$3"
    ns2="$4"
    if2="$5"
    addr2="$6"

    if ! ip -n "$ns1" link show "$if1" >/dev/null 2>&1; then
        ip link add "$if1" type veth peer name "$if2"
        ip link set "$if1" netns "$ns1"
        ip link set "$if2" netns "$ns2"
    fi

    ip -n "$ns1" addr replace "$addr1" dev "$if1"
    ip -n "$ns2" addr replace "$addr2" dev "$if2"

    ip -n "$ns1" link set "$if1" up
    ip -n "$ns2" link set "$if2" up
}

echo "Configuring four underlay links..."

create_link vtep-a a-r1 10.62.0.1/30 r1 r1-a 10.62.0.2/30
create_link r1 r1-b 10.62.0.5/30 vtep-b b-r1 10.62.0.6/30
create_link vtep-a a-r2 10.62.0.9/30 r2 r2-a 10.62.0.10/30
create_link r2 r2-b 10.62.0.13/30 vtep-b b-r2 10.62.0.14/30

# Enable forwarding on both routers.
ip netns exec r1 sysctl -qw net.ipv4.ip_forward=1
ip netns exec r2 sysctl -qw net.ipv4.ip_forward=1

# Stable VTEP endpoint addresses.
ip -n vtep-a addr replace 10.62.255.1/32 dev lo
ip -n vtep-b addr replace 10.62.255.2/32 dev lo

# Routes on underlay routers.
ip -n r1 route replace 10.62.255.1/32 via 10.62.0.1
ip -n r1 route replace 10.62.255.2/32 via 10.62.0.6
ip -n r2 route replace 10.62.255.1/32 via 10.62.0.9
ip -n r2 route replace 10.62.255.2/32 via 10.62.0.14

# Routes between the two VTEPs using primary and backup routers.
# Route replace only updates the specified metric entry.
ip -n vtep-a route replace 10.62.255.2/32 via 10.62.0.2 metric 100
ip -n vtep-a route replace 10.62.255.2/32 via 10.62.0.10 metric 200

ip -n vtep-b route replace 10.62.255.1/32 via 10.62.0.5 metric 100
ip -n vtep-b route replace 10.62.255.1/32 via 10.62.0.13 metric 200

echo "Underlay setup completed."
echo "Checking selected primary route..."
ip -n vtep-a route get 10.62.255.2

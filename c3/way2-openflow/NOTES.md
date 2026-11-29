# Way 2: OpenFlow (Open vSwitch) — to do after Way 1 works

Plan: on each VTEP, replace the Linux bridge `br-iot` with an OVS bridge and write the
same policy from `../policy.env` as flow rules with `ovs-ofctl` (as in Week 4).

- Install: `apk add openvswitch`, then start `ovsdb-server` and `ovs-vswitchd`.
- Docker Desktop's kernel probably has no OVS kernel module, so use the userspace datapath:
  `ovs-vsctl add-br br-iot-ovs -- set bridge br-iot-ovs datapath_type=netdev`.
- Underlay rules (VXLAN from unknown VTEP / unknown VNI) can't move into OVS unless OVS also
  terminates the VXLAN tunnel (`type=vxlan` port with `options:key=1003`). Decide that in an ADR:
  it's a real difference between the two ways, and worth measuring.
- Set `fail-mode secure` and record what happens to the policy if the controller/rules are lost.
- Keep it in separate apply.sh / remove.sh scripts so C2's topology stays unchanged.

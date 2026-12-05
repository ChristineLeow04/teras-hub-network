# Teras Hub pipeline image (C4). One image for the whole pipeline:
#  - teras-c2 is created from it (privileged): network namespaces, C2 + C3 scripts, PLAN/APPLY/VERIFY
#  - CHECK can run in a non-privileged container from the same image (no network needed)
# Versions are pinned to what Alpine 3.20 ships (checked 2026-12-05) so a later rebuild behaves the same.
# Build (from the repo root):  docker build -t teras-hub-runner:1 c4/runner
FROM alpine:3.20

# C2: iproute2 iputils tcpdump bash
# C3: nftables openvswitch ethtool iperf3 coreutils netcat-openbsd
# C1/C4: python3 py3-yaml libyang (yanglint), py3-pip (only to install pyang, which Alpine does not package)
RUN apk add --no-cache \
        iproute2=6.9.0-r0 \
        iputils=20240117-r0 \
        tcpdump=4.99.4-r1 \
        bash=5.2.26-r0 \
        nftables=1.0.9-r2 \
        openvswitch=2.17.9-r1 \
        ethtool=6.7-r0 \
        iperf3=3.17.1-r0 \
        coreutils=9.5-r2 \
        netcat-openbsd=1.226-r0 \
        python3=3.12.13-r0 \
        py3-yaml=6.0.1-r3 \
        py3-pip=24.0-r2 \
        libyang=2.1.148-r1 \
 && pip install --no-cache-dir --break-system-packages pyang==2.7.1

WORKDIR /workspace
CMD ["sh"]

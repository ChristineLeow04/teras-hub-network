# Teras Hub pipeline image (C4). One image for the whole pipeline:
#  - teras-c2 is created from it (privileged): network namespaces, C2 + C3 scripts, PLAN/APPLY/VERIFY
#  - CHECK can run in a non-privileged container from the same image (no network needed)
# Build (from the repo root):  docker build --provenance=false -t teras-hub-runner:1 c4/runner
#   --provenance=false keeps the image ID stable across cached rebuilds (ADR-004).
#
# Version pinning:
#  - apk packages use "~" pins (pkg~MAJOR.MINOR). Alpine deletes old package revisions from its mirrors
#    when it ships a fix, so exact "=" pins would stop building after an update; "~" still accepts the
#    newest patch of the same major.minor. The exact versions a build got are recorded in
#    c1/evidence/tooling.txt (and can be listed with: apk info -v).
#  - pyang comes from pip (Alpine does not package it) and is pinned exactly: PyPI keeps old releases.
#  - Versions chosen from what Alpine 3.20 shipped on 2026-12-05.
FROM alpine:3.20

# C2: iproute2 iputils tcpdump bash
# C3: nftables openvswitch ethtool iperf3 coreutils netcat-openbsd
# C1/C4: python3 py3-yaml libyang (yanglint), py3-pip (only to install pyang)
RUN apk add --no-cache \
        iproute2~6.9 \
        iputils~20240117 \
        tcpdump~4.99 \
        bash~5.2 \
        nftables~1.0 \
        openvswitch~2.17 \
        ethtool~6.7 \
        iperf3~3.17 \
        coreutils~9.5 \
        netcat-openbsd~1.226 \
        python3~3.12 \
        py3-yaml~6.0 \
        py3-pip~24.0 \
        libyang~2.1 \
 && pip install --no-cache-dir --break-system-packages pyang==2.7.1

WORKDIR /workspace
CMD ["sh"]

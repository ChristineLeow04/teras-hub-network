#!/bin/sh
# Print the versions of the tools C1 uses (pyang, yanglint/libyang, Python, PyYAML)
# and where the IETF modules are. Read-only. Run it inside a container, e.g.:
#   docker run --rm -v "${PWD}:/workspace" -w /workspace teras-hub-runner:1 sh c1/tooling.sh
echo "date (UTC):   $(date -u '+%Y-%m-%d %H:%M:%S')"
. /etc/os-release 2>/dev/null && echo "os:           $PRETTY_NAME"
echo "python3:      $(python3 --version 2>&1)"
echo "pyyaml:       $(python3 -c 'import yaml; print(yaml.__version__)' 2>&1)"
echo "pyang:        $(pyang --version 2>&1)"
echo "yanglint:     $(yanglint --version 2>&1)"
echo "IETF modules (ietf-inet-types.yang) found at:"
find / -name 'ietf-inet-types*.yang' -not -path '/proc/*' 2>/dev/null | sed 's/^/  /'

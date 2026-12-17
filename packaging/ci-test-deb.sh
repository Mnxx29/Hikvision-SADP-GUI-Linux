#!/bin/bash
# Run inside a clean Debian/Ubuntu Docker container to verify .deb install, runtime, tests, and removal.
set -euxo pipefail

: "${VERSION:?VERSION must be set}"
: "${EXPECTED_QT:?EXPECTED_QT must be set}"

export DEBIAN_FRONTEND=noninteractive
export QT_QPA_PLATFORM=offscreen

# Debian 11 (Bullseye) reached EOL in Aug 2026; its security pool lives on archive.debian.org.
if grep -q '^VERSION_CODENAME=bullseye$' /etc/os-release; then
    cat > /etc/apt/sources.list <<'EOF'
deb http://archive.debian.org/debian bullseye main
deb http://archive.debian.org/debian-security bullseye-security main
EOF
    printf 'Acquire::Check-Valid-Until "false";\n' > /etc/apt/apt.conf.d/99archive
fi

apt-get update
apt-get install -y --no-install-recommends fonts-dejavu-core
apt-get install -y "/workspace/dist/hikvision-sadp-gui_${VERSION}_amd64.deb"

# Verify installed helper executes on this distro
test -x /opt/hikvision-sadp/sadp-linux-amd64
HELP_OUT="$(/opt/hikvision-sadp/sadp-linux-amd64 --help 2>&1 || true)"
printf '%s\n' "$HELP_OUT" | grep -qi 'sadp'
test -x /usr/bin/sadp-gui

# Verify expected Qt backend and run the test suite against installed modules
PYTHONPATH=/opt/hikvision-sadp python3 -c '
import os, qt_compat
expected = os.environ["EXPECTED_QT"]
print("QT_API =", qt_compat.QT_API)
assert qt_compat.QT_API == expected, f"Expected {expected}, got {qt_compat.QT_API}"
'
PYTHONPATH=/opt/hikvision-sadp python3 -m unittest discover -s /workspace/tests -v

# Verify clean removal
apt-get remove -y hikvision-sadp-gui
test ! -e /etc/sysctl.d/60-hikvision-sadp.conf
test ! -e /etc/apt/sources.list.d/hikvision-sadp-gui.sources
test ! -e /usr/share/keyrings/hikvision-sadp-gui.gpg

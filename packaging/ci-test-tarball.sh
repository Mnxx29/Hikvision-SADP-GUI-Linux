#!/bin/bash
# Run inside a clean Fedora/Arch Docker container to verify tarball install, runtime, tests, and uninstall.
set -euxo pipefail

: "${VERSION:?VERSION must be set}"
: "${INSTALL_DEPS:?INSTALL_DEPS must be set}"

export QT_QPA_PLATFORM=offscreen

eval "$INSTALL_DEPS"

TMP_DIR="$(mktemp -d)"
trap 'rm -rf -- "$TMP_DIR"' EXIT
tar -xzf "/workspace/dist/hikvision-sadp-gui_${VERSION}_linux_amd64.tar.gz" -C "$TMP_DIR"
cd "$TMP_DIR/hikvision-sadp-gui_${VERSION}_linux_amd64"
bash install.sh

# Verify installed helper and launcher
test -x /opt/hikvision-sadp/sadp-linux-amd64
HELP_OUT="$(/opt/hikvision-sadp/sadp-linux-amd64 --help 2>&1 || true)"
printf '%s\n' "$HELP_OUT" | grep -qi 'sadp'
test -x /usr/local/bin/sadp-gui

# Verify installed Python modules and run the full test suite
PYTHONPATH=/opt/hikvision-sadp python3 -c 'import qt_compat; print("QT_API =", qt_compat.QT_API)'
PYTHONPATH=/opt/hikvision-sadp python3 -m unittest discover -s /workspace/tests -v

# Verify clean uninstall
bash uninstall.sh
test ! -d /opt/hikvision-sadp
test ! -e /etc/sysctl.d/60-hikvision-sadp.conf

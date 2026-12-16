#!/bin/bash
# Build or update the static APT repository directory intended for GitHub Pages.
# Usage: bash packaging/build-apt-repo.sh <deb-file> <repo-dir> [gpg-key-id]
set -euo pipefail
umask 022
export LC_ALL=C

if [ "$#" -lt 2 ] || [ "$#" -gt 3 ]; then
    echo "Usage: $0 <deb-file> <repo-dir> [gpg-key-id]" >&2
    exit 1
fi

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DEB_FILE="$1"
REPO_DIR="$2"
GPG_KEY_ID="${3:-}"

[ -f "$DEB_FILE" ] || { echo "Debian package not found: $DEB_FILE" >&2; exit 1; }
for cmd in dpkg-deb dpkg-scanpackages apt-ftparchive gpg gzip; do
    command -v "$cmd" >/dev/null 2>&1 || { echo "Missing required command: $cmd" >&2; exit 1; }
done

if [ -z "$GPG_KEY_ID" ]; then
    GPG_KEY_ID="$(gpg --list-secret-keys --with-colons | awk -F: '$1=="fpr" {print $10; exit}')"
fi
[ -n "$GPG_KEY_ID" ] || { echo "No GPG secret key found in GNUPGHOME." >&2; exit 1; }

APT_DIR="$REPO_DIR/apt"
POOL_DIR="$APT_DIR/pool/main"
DIST_DIR="$APT_DIR/dists/stable"
BIN_DIR="$DIST_DIR/main/binary-amd64"

mkdir -p "$POOL_DIR" "$BIN_DIR"
install -m 644 "$DEB_FILE" "$POOL_DIR/$(basename "$DEB_FILE")"

# Export public signing key in both binary (.gpg) and ASCII-armored (.asc) forms.
gpg --batch --yes --export "$GPG_KEY_ID" > "$REPO_DIR/hikvision-sadp-gui.gpg"
gpg --batch --yes --armor --export "$GPG_KEY_ID" > "$REPO_DIR/hikvision-sadp-gui.asc"
install -m 644 "$ROOT_DIR/packaging/apt/hikvision-sadp-gui.sources" "$REPO_DIR/hikvision-sadp-gui.sources"

(
    cd "$APT_DIR"
    dpkg-scanpackages --multiversion --arch amd64 pool/main > dists/stable/main/binary-amd64/Packages
    gzip -9n -k -f dists/stable/main/binary-amd64/Packages
)

TMP_RELEASE="$(mktemp)"
trap 'rm -f -- "$TMP_RELEASE"' EXIT
(
    cd "$DIST_DIR"
    rm -f Release Release.gpg InRelease
    apt-ftparchive \
        -o APT::FTPArchive::Release::Origin="Hikvision SADP GUI Linux" \
        -o APT::FTPArchive::Release::Label="Hikvision SADP GUI Linux" \
        -o APT::FTPArchive::Release::Suite="stable" \
        -o APT::FTPArchive::Release::Codename="stable" \
        -o APT::FTPArchive::Release::Architectures="amd64" \
        -o APT::FTPArchive::Release::Components="main" \
        -o APT::FTPArchive::Release::Description="APT repository for SADP for Linux (hikvision-sadp-gui)" \
        release . > "$TMP_RELEASE"
)
mv "$TMP_RELEASE" "$DIST_DIR/Release"
chmod 644 "$DIST_DIR/Release"

gpg_sign() {
    if [ -n "${APT_GPG_PASSPHRASE:-}" ]; then
        printf '%s' "$APT_GPG_PASSPHRASE" | gpg --batch --yes --pinentry-mode loopback --passphrase-fd 0 "$@"
    else
        gpg --batch --yes --pinentry-mode loopback "$@"
    fi
}

gpg_sign --local-user "$GPG_KEY_ID" --digest-algo SHA256 --armor --detach-sign \
    --output "$DIST_DIR/Release.gpg" "$DIST_DIR/Release"
gpg_sign --local-user "$GPG_KEY_ID" --digest-algo SHA256 --clearsign \
    --output "$DIST_DIR/InRelease" "$DIST_DIR/Release"

touch "$REPO_DIR/.nojekyll"
DEB_VERSION="$(dpkg-deb -f "$DEB_FILE" Version)"
FORMATTED_FPR="$(printf '%s' "$GPG_KEY_ID" | sed 's/.\{4\}/& /g; s/ $//')"

mkdir -p "$REPO_DIR/assets"
install -m 644 "$ROOT_DIR/assets/hikvision-sadp-128.png" "$REPO_DIR/assets/hikvision-sadp-128.png"
install -m 644 "$ROOT_DIR/assets/hikvision-sadp-256.png" "$REPO_DIR/assets/hikvision-sadp-256.png"
install -m 644 "$ROOT_DIR/docs/GUI.png" "$REPO_DIR/assets/GUI.png"

sed \
    -e "s|@VERSION@|${DEB_VERSION}|g" \
    -e "s|@GPG_FPR@|${FORMATTED_FPR}|g" \
    "$ROOT_DIR/packaging/pages/index.html" > "$REPO_DIR/index.html"
chmod 644 "$REPO_DIR/index.html"

printf 'APT repository updated in %s (v%s)\n' "$REPO_DIR" "$DEB_VERSION"

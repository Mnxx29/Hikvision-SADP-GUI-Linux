#!/bin/bash
# One-time helper to generate a dedicated GPG signing key for the GitHub Pages APT repo.
# Writes ONLY the public key into packaging/apt/hikvision-sadp-gui.gpg and exports the
# private key to a temporary file outside the repository for GitHub Actions Secrets.
set -euo pipefail
umask 077

command -v gpg >/dev/null 2>&1 || { echo 'gpg is required to generate the signing key.' >&2; exit 1; }

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PUB_OUT="$ROOT_DIR/packaging/apt/hikvision-sadp-gui.gpg"
TMP_GNUPG="$(mktemp -d)"
PRIV_OUT="$(mktemp "${TMPDIR:-/tmp}/hikvision-sadp-apt-private-key.XXXXXX.asc")"
trap 'rm -rf -- "$TMP_GNUPG"' EXIT
chmod 700 "$TMP_GNUPG"

export GNUPGHOME="$TMP_GNUPG"

cat > "$TMP_GNUPG/keygen.batch" <<'EOF'
Key-Type: RSA
Key-Length: 4096
Name-Real: Hikvision SADP GUI Linux APT Repository
Name-Email: apt@hikvision-sadp-gui-linux.local
Expire-Date: 0
%no-protection
%commit
EOF

gpg --batch --generate-key "$TMP_GNUPG/keygen.batch"
FPR="$(gpg --list-secret-keys --with-colons | awk -F: '$1=="fpr" {print $10; exit}')"

mkdir -p "$(dirname "$PUB_OUT")"
gpg --batch --yes --export "$FPR" > "$PUB_OUT"
chmod 644 "$PUB_OUT"
gpg --batch --yes --armor --export-secret-keys "$FPR" > "$PRIV_OUT"

cat <<EOF

Signing key generated successfully!
  Fingerprint: $FPR
  Public key:  $PUB_OUT (commit this file to git)
  Private key: $PRIV_OUT (DO NOT commit this file)

Next steps:
  1. Open GitHub -> Settings -> Secrets and variables -> Actions -> New repository secret
     Name:  APT_GPG_PRIVATE_KEY
     Value: full contents of $PRIV_OUT
  2. Delete $PRIV_OUT after saving the secret.
  3. Enable GitHub Pages -> Source: "Deploy from a branch" -> Branch: "gh-pages" / "/ (root)".
  4. Commit packaging/apt/hikvision-sadp-gui.gpg and push a release tag (or run Release workflow with publish_apt=true).
EOF

#!/bin/sh
# Install the Blood toolchain BloodProof is built and tested with, verifying
# the download against a SHA-256 pinned here (not only against the checksum
# file that ships beside it in the same release).
#
#   scripts/install-blood.sh [PREFIX]      # default: $HOME/.local/opt/blood-0.0.30
#   export PATH="$PREFIX:$PATH"
set -eu
VERSION=0.0.30
PREFIX=${1:-"$HOME/.local/opt/blood-$VERSION"}

case "$(uname -s)-$(uname -m)" in
  Linux-aarch64|Linux-arm64)
    TARGET=linux-arm64; SHA=db755c912a1de54152ba1cb7bebcc0cf7266356416df4f29e650df3bae96a387 ;;
  Linux-x86_64)
    TARGET=linux-x86_64; SHA=634709a5df3dcea0b6922ad6d48c426cfe92987f1457c4a13e678ab4915cf1ab ;;
  Darwin-arm64)
    TARGET=macos-arm64; SHA=302e8fa1c7cdf15822870f8c4577eb7fd1f4796f06beedba6f545f2ac55007ed ;;
  *)
    echo "install-blood: no pinned Blood $VERSION build for $(uname -s) $(uname -m)" >&2
    exit 1 ;;
esac

if [ -x "$PREFIX/blood" ]; then
  echo "install-blood: $("$PREFIX/blood" --version) already in $PREFIX"
  exit 0
fi

TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT
URL="https://github.com/anomalyco/blood/releases/download/v$VERSION/blood-$VERSION-$TARGET.tar.gz"
curl -fsSL --proto '=https' -o "$TMP/blood.tgz" "$URL"
if command -v sha256sum >/dev/null 2>&1; then
  echo "$SHA  $TMP/blood.tgz" | sha256sum -c - >/dev/null
else
  echo "$SHA  $TMP/blood.tgz" | shasum -a 256 -c - >/dev/null
fi
mkdir -p "$PREFIX"
tar xzf "$TMP/blood.tgz" -C "$PREFIX"
echo "install-blood: $("$PREFIX/blood" --version) installed in $PREFIX (SHA-256 verified)"
echo "  export PATH=\"$PREFIX:\$PATH\""

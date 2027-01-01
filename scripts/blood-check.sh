#!/bin/sh
# Cross-check: build and run every example with the real Blood compiler, so
# that BloodProof's input is known to be valid Blood and its verdicts can be
# compared with what Blood itself does at runtime.
#
# Uses the pinned, network-isolated image from blood-security-lab
# (blood 0.0.28, SHA-256 pinned). Build it there first:
#   docker build -t blood-security-lab ../blood-security-lab/docker
#
# macOS Docker may refuse to mount ~/Documents, so the examples are staged
# in /tmp first.
set -eu
IMAGE=${BLOOD_IMAGE:-blood-security-lab}
HERE=$(cd "$(dirname "$0")/.." && pwd)
STAGE=$(mktemp -d /tmp/bloodproof-blood.XXXXXX)
trap 'rm -rf "$STAGE"' EXIT
cp "$HERE"/examples/*.blood "$STAGE"/

docker run --rm --network none --memory 2g --pids-limit 512 \
  -v "$STAGE":/src:ro "$IMAGE" sh -c '
    cp -r /src /tmp/w && cd /tmp/w
    echo "blood: $(blood -V 2>&1)"
    for f in *.blood; do
      timeout 60 blood run "$f" > out.txt 2>&1; rc=$?
      printf "%-20s exit=%-4s %s\n" "$f" "$rc" "$( (grep -m1 "blood trap" out.txt || head -1 out.txt) | cut -c1-90)"
    done'

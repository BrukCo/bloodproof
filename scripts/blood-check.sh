#!/bin/sh
# Cross-check: build and run every example with the real Blood compiler, so
# that BloodProof's input is known to be valid Blood and its verdicts can be
# compared with what Blood itself does at runtime.
#
# Uses the pinned, network-isolated image from blood-security-lab
# (every download SHA-256 pinned). Its default pin is blood 0.0.28:
#   docker build -t blood-security-lab ../blood-security-lab/docker
# For blood 0.0.30, the current release, build with its pins and select it:
#   docker build -t blood-security-lab:0.0.30 \
#     --build-arg BLOOD_VERSION=0.0.30 \
#     --build-arg BLOOD_SHA256_ARM64=db755c912a1de54152ba1cb7bebcc0cf7266356416df4f29e650df3bae96a387 \
#     --build-arg BLOOD_SHA256_X64=634709a5df3dcea0b6922ad6d48c426cfe92987f1457c4a13e678ab4915cf1ab \
#     --build-arg BLOOD_COMMIT=c28f09053cb2fdabfd3bd6ee6aa8222ad3614309 \
#     ../blood-security-lab/docker
#   BLOOD_IMAGE=blood-security-lab:0.0.30 scripts/blood-check.sh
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

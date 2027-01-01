#!/bin/sh
# Run scripts/ci.sh in the same container CI uses (Ubuntu 26.04, its Z3,
# OpenSSL and Clang), from any machine with Docker. Use it before pushing:
# a different Z3 can pick a different counterexample, which is how a test
# that passed on macOS failed in CI.
#
#   sh scripts/ci-docker.sh
#
# The working tree (tracked and new files, not ignored ones) is copied in; nothing is
# written back to the checkout. Only apt and the pinned Blood download use the network.
set -eu
HERE=$(cd "$(dirname "$0")/.." && pwd)
IMAGE=${CI_IMAGE:-ubuntu:26.04}
# macOS Docker may refuse to mount ~/Documents, so stage in /tmp.
STAGE=$(mktemp -d /tmp/bloodproof-ci.XXXXXX)
trap 'rm -rf "$STAGE"' EXIT
# COPYFILE_DISABLE keeps macOS tar from adding ._* metadata files.
(cd "$HERE" && git ls-files -z --cached --others --exclude-standard | COPYFILE_DISABLE=1 tar --null -T - -czf "$STAGE/src.tgz")

docker run --rm -v "$STAGE":/in:ro "$IMAGE" sh -euc '
  apt-get update -qq
  DEBIAN_FRONTEND=noninteractive apt-get install -y -qq --no-install-recommends \
    ca-certificates curl git clang lld z3 openssl >/dev/null
  mkdir /w && cd /w && tar xzf /in/src.tgz
  sh scripts/install-blood.sh /opt/blood
  PATH=/opt/blood:$PATH sh scripts/ci.sh'

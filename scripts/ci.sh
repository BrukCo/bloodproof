#!/bin/sh
# Everything CI checks, in one command. CI runs this script, so a green run
# here is a green run there (on the same toolchain: see scripts/ci-docker.sh).
#
#   sh scripts/ci.sh [OUT]     # evidence files go to OUT (default bin/evidence)
#
# Needs blood 0.0.30, z3, OpenSSL 3.5+ and clang on PATH (see README, "Try it").
set -eu
cd "$(dirname "$0")/.."
OUT=${1:-bin/evidence}
mkdir -p "$OUT"
step() { printf '\n== %s\n' "$*"; }

step "toolchain"
blood --version
z3 --version
"${BLOODPROOF_OPENSSL:-openssl}" version

step "build"
blood build bloodproof.main -o bin/bloodproof

step "tests"
blood test

step "proof gate: the certified example still checks, signed by the committed key"
bin/bloodproof check examples/ledger.blood --cert examples/ledger.cert.json --trust examples/ledger.pub.pem

step "the teaching examples are still refused"
if bin/bloodproof prove examples/requires_gap.blood examples/traps.blood examples/termination.blood --no-replay >"$OUT/refused.txt" 2>&1; then
  cat "$OUT/refused.txt"
  echo "ci: the teaching examples were accepted; they must be refused" >&2
  exit 1
fi
echo "refused, as they must be (details in $OUT/refused.txt)"

step "model against compiler: differential record for this toolchain"
bin/bloodproof differential fixtures/boundaries.blood --profile dev --profile release --record "$OUT/differential.json"

step "run receipt, checked the way a downstream job would"
bin/bloodproof check examples/ledger.blood --cert examples/ledger.cert.json --trust examples/ledger.pub.pem --receipt "$OUT/ledger.receipt.json"
bin/bloodproof verify-receipt --receipt "$OUT/ledger.receipt.json" examples/ledger.blood --cert examples/ledger.cert.json

printf '\nci: all checks passed. Evidence in %s\n' "$OUT"

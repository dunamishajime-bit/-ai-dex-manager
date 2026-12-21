#!/usr/bin/env bash
set -euo pipefail

runtime_sha=${H48_PERMIT_BUILD_SHA:-a8808a1f5b9295ca4bbb00d3fb16c4faefe89084}
case "$runtime_sha" in
  a8808a1f5b9295ca4bbb00d3fb16c4faefe89084|6d10d5f20fa0c0f1c018d2157cea6543be016506|c5b94b99d83ceac8f64b37bddb6318f8008b50fe|83a59606dbd20a216017b8eb10e2c7ecae40bfa0|6bce028ec5c3b2becb1f969cca8efacc316377bd) ;;
  *) exit 2 ;;
esac
controller="$PWD"
cd h48-verified-source
test "$(git rev-parse HEAD)" = "$runtime_sha"
npm ci --ignore-scripts --no-audit --no-fund
mkdir -p scripts/ops/deploy
cp "$controller/scripts/ops/deploy/disdex_h48_stop8_permit_preparation.mts" scripts/ops/deploy/
./node_modules/.bin/esbuild scripts/ops/deploy/disdex_h48_stop8_permit_preparation.mts \
  --bundle --platform=node --format=esm --target=node20 --minify \
  --outfile="$controller/.h48-permit-preparation.mjs"
test "$(wc -c < "$controller/.h48-permit-preparation.mjs")" -le 262144
if [[ "${1:-}" == test ]]; then
  ./node_modules/.bin/tsx --test tests/hype-h48-stop8-certificate-preparation.test.ts
fi

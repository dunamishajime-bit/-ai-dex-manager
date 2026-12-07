#!/usr/bin/env bash
set -euo pipefail

runtime_sha=83e0e60b73f7722e5956d24ddc28f75c512f6ab5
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

import { strict as assert } from "node:assert";
import { spawnSync } from "node:child_process";
import { mkdtempSync, rmSync } from "node:fs";
import { createRequire } from "node:module";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { test } from "node:test";

const require = createRequire(import.meta.url);

test("running the staged CommonJS issuer bundle reaches its Root argument gate", () => {
  const directory = mkdtempSync(join(tmpdir(), "disdex-v4-issuer-test-"));
  try {
    const bundle = join(directory, "disdex-v4-scoped-hold-preflight.cjs");
    const esbuild = require.resolve("esbuild/bin/esbuild");
    const built = spawnSync(process.execPath, [
      esbuild, "scripts/ops/root/disdex-v4-scoped-hold-preflight.ts",
      "--bundle", "--platform=node", "--format=cjs", "--packages=external", "--outfile=" + bundle,
    ], { encoding: "utf8" });
    assert.equal(built.status, 0, built.stderr);

    const tested = spawnSync(process.execPath, [bundle], {
      encoding: "utf8",
      env: { ...process.env, NODE_PATH: dirname(dirname(dirname(esbuild))) },
    });
    assert.equal(tested.status, 1, tested.stderr);
    assert.match(tested.stderr, /^V4_SCOPED_ROOT_PREFLIGHT_ROOT_AND_EXACT_ARGS_REQUIRED\s*$/);
  } finally {
    rmSync(directory, { recursive: true, force: true });
  }
});

/**
 * Adapter for the verified STABLE4 DD30 research engine.
 *
 * The annual and six-regime replay lives in the pinned Python research
 * modules. This TypeScript entry point only selects contract or explicit
 * monitor-only replay mode; it contains no portfolio simulation and never
 * grants order authority.
 */
import {spawnSync} from "node:child_process";
import {fileURLToPath} from "node:url";
import {dirname, resolve} from "node:path";

const repoRoot = resolve(dirname(fileURLToPath(import.meta.url)), "../..");
const engine = resolve(repoRoot, "scripts/research/stable4_dd30_research_engine.py");
const mode = process.env.DISDEX_STABLE4_NATIVE_ENGINE_MODE ?? "contract";
const python = process.platform === "win32" ? "python" : "python3";

function required(name: string): string {
  const value = process.env[name];
  if (!value) throw new Error(`${name}_REQUIRED`);
  return value;
}

const args = mode === "contract"
  ? [engine, "--contract-only"]
  : mode === "run"
    ? [engine, "--annual-output", required("DISDEX_STABLE4_NATIVE_ANNUAL_OUTPUT"),
      "--synthetic-output", required("DISDEX_STABLE4_NATIVE_SYNTHETIC_OUTPUT"),
      "--parity", required("DISDEX_STABLE4_QAON7_PARITY"),
      "--synthetic-input-root", required("DISDEX_STABLE4_SYNTHETIC_INPUT_ROOT")]
    : (() => { throw new Error("STABLE4_NATIVE_ENGINE_MODE_INVALID"); })();

const child = spawnSync(python, args, {
  cwd: repoRoot,
  env: {...process.env, PYTHONUNBUFFERED: "1"},
  stdio: "inherit",
  windowsHide: true,
});
if (child.error) throw child.error;
if (child.status !== 0) process.exitCode = child.status ?? 1;

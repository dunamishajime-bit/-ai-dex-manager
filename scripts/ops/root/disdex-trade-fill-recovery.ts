import { AsterV3Client } from "../../../lib/aster-v3-client";
import { assertRecoveryReadOnlyRequest, readBoundedJson, validateRecoveryConfig, readRecoveryInputs, readRecoveryState, runRecoveryCycle } from "../../../lib/trade-fill-recovery-worker";

async function main() {
  const cycleStartedAt = Date.now();
  const args = process.argv.slice(2);
  const configIndex = args.indexOf("--config");
  if (configIndex < 0 || !args[configIndex + 1] || !args.includes("--once")) throw Error("FILL_RECOVERY_ARGUMENTS_REQUIRED");
  const config = validateRecoveryConfig(await readBoundedJson(args[configIndex + 1], 64 * 1024));
  const inputs = await readRecoveryInputs(config, Date.now());
  const state = await readRecoveryState(config);
  if (args.includes("--inspect-only")) {
    console.log(JSON.stringify({ component: "trade-fill-recovery", status: inputs.issues.length ? "SOURCE_REVIEW" : "READONLY_READY",
      candidates: inputs.candidates.length, issues: inputs.issues.map(x => ({runner: x.runner, reason: x.reason})),
      sources: {HYPE: inputs.activeHypeSourceSha, V4: inputs.activeV4SourceSha}, baselineAt: config.baselineAt, venueCalls: 0, emailsSent: 0, ordersSent: 0 }));
    if (inputs.issues.length) process.exitCode = 2;
    return;
  }
  if (process.env.DISDEX_ASTER_GLOBAL_RATE_BUDGET_PATH !== "/var/lib/disdex/shared/aster-rate-budget.json")
    throw Error("FILL_RECOVERY_SHARED_RATE_BUDGET_REQUIRED");
  const rawPrivateKey = process.env.ASTER_API_PRIVATE_KEY?.trim() ?? "";
  const privateKey = rawPrivateKey.startsWith("0x") ? rawPrivateKey : `0x${rawPrivateKey}`;
  if (!/^0x[0-9a-fA-F]{64}$/.test(privateKey)) throw Error("FILL_RECOVERY_SIGNED_READ_CREDENTIALS_REQUIRED");
  const client = new AsterV3Client({ userAddress: process.env.ASTER_USER_ADDRESS, privateKey: privateKey as `0x${string}`,
    requestTimeoutMs: 8_000, readOnlyRateLimitMaxRetries: 0,
    userAgent: "DisDex-Trade-Fill-Notification-Recovery/1.0",
    fetchImpl: async (input, init) => {
      assertRecoveryReadOnlyRequest(input, init);
      return fetch(input, { ...init, redirect: "error" });
    },
  });
  if (!client.hasTradingCredentials()) throw Error("FILL_RECOVERY_SIGNED_READ_CREDENTIALS_REQUIRED");
  const result = await runRecoveryCycle(config, inputs, state, {
    getOrder: (symbol, cid) => client.getOrder(symbol, cid),
    getUserTrades: (symbol, window) => client.getUserTrades(symbol, window),
  }, cycleStartedAt);
  console.log(JSON.stringify({ component: "trade-fill-recovery", status: result.errors ? "RETRY_PENDING" : "OK", ...result,
    checkedAt: new Date().toISOString(), ordersSent: 0, cancelsSent: 0, positionChangesSent: 0 }));
  // A signed GET can report that an order is not yet visible. The
  // worker persists the retry without emitting a fill or closing ownership.
  if (result.errors > result.deferredNotVisible) process.exitCode = 2;
}
main().catch((error: unknown) => { console.error(JSON.stringify({ component: "trade-fill-recovery", status: "FAIL_CLOSED",
  reason: error instanceof Error && /^FILL_RECOVERY_[A-Z_]+$/.test(error.message) ? error.message : "CONFIG_SOURCE_OR_STATE_CHECK_FAILED",
  ordersSent: 0, cancelsSent: 0 })); process.exitCode = 1; });

import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { mkdir, mkdtemp, readFile, rm, utimes, writeFile } from "node:fs/promises";
import { createHash } from "node:crypto";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import test from "node:test";
import { reserveAsterGlobalRateSlot } from "../lib/disdex-aster-global-rate-budget";
import { shareAsterClosedKlines } from "../lib/disdex-aster-shared-reads";
import { AsterApiError, AsterV3Client } from "../lib/aster-v3-client";
import { classifyAsterRateBudgetFailure } from "../lib/disdex-aster-rate-budget-policy";

const width = 300_000;
const startTime = 1_800_000_000_000;
const endTime = startTime + 2 * width - 1;
const request = { baseUrl: "https://fapi.asterdex.com", symbol: "BTCUSDT", interval: "5m", startTime, endTime, limit: 2 };
const rows = [startTime, startTime + width].map(at =>
  [at, "10", "11", "9", "10", "5", at + width - 1, "50", 1, "2", "20", "0"]);

test("coalesces exact closed candles across separate Node processes", async t => {
  const directory = await mkdtemp(join(tmpdir(), "aster-shared-capacity-"));
  t.after(() => rm(directory, { recursive: true, force: true }));
  const count = join(directory, "requests.log");
  const script = `
    const fs = require('node:fs');
    const { shareAsterClosedKlines } = require(${JSON.stringify(resolve("lib/disdex-aster-shared-reads.ts"))});
    shareAsterClosedKlines(${JSON.stringify(request)}, async () => {
      fs.appendFileSync(${JSON.stringify(count)}, "1\\n");
      await new Promise(done => setTimeout(done, 160));
      return ${JSON.stringify(rows)};
    }, { directory: ${JSON.stringify(directory)}, now: () => ${endTime + 2} })
      .then(result => { if(result.length !== 2) process.exitCode = 2; })
      .catch(error => { console.error(error); process.exitCode = 1; });
  `;
  const worker = () => new Promise<void>((done, fail) => {
    const child = spawn(process.execPath, ["--import", "tsx", "--eval", script], { stdio: ["ignore", "ignore", "pipe"] });
    let errors = "";
    child.stderr.on("data", data => { errors += String(data); });
    child.on("error", fail);
    child.on("exit", code => code === 0 ? done() : fail(new Error(errors || String(code))));
  });
  await Promise.all([worker(), worker(), worker()]);
  assert.equal(await readFile(count, "utf8"), "1\n");
});

test("a gap never becomes a reusable candle or a successful result", async t => {
  const directory = await mkdtemp(join(tmpdir(), "aster-shared-gap-"));
  t.after(() => rm(directory, { recursive: true, force: true }));
  const options = { directory, now: () => endTime + 2 };
  await assert.rejects(shareAsterClosedKlines(request, async () => rows.slice(1), options), /ASTER_CLOSED_KLINES_INCOMPLETE/);
  assert.deepEqual(await shareAsterClosedKlines(request, async () => rows, options), rows);
});

test("a future close, different contract scope or unsupported host cannot reuse a window", async t => {
  const directory = await mkdtemp(join(tmpdir(), "aster-shared-scope-"));
  t.after(() => rm(directory, { recursive: true, force: true }));
  const options = { directory, now: () => endTime + 2 };
  await shareAsterClosedKlines(request, async () => rows, options);
  for (const [different, now] of [
    [{ ...request, symbol: "ETHUSDT" }, options.now],
    [{ ...request, baseUrl: "https://fapi.asterdex-testnet.com" }, options.now],
    [request, () => endTime],
  ] as const) {
    await assert.rejects(shareAsterClosedKlines(different, async () => {
      throw new Error("fresh source needed");
    }, { directory, now }), /fresh source needed/);
  }
});

test("a mocked HTTP 429 is distinct from a local pre-transport deferral", async () => {
  const client = new AsterV3Client({
    readOnlyRateLimitMaxRetries: 0,
    fetchImpl: async () => new Response(JSON.stringify({ code: -1003 }), { status: 429 }),
  });
  await assert.rejects(client.getKlines("BTCUSDT", "5m"), error =>
    error instanceof AsterApiError && error.status === 429 && classifyAsterRateBudgetFailure(error) === undefined);
  assert.equal(classifyAsterRateBudgetFailure(new Error("ASTER_GLOBAL_RATE_BUDGET_SATURATED:3000"))?.kind,
    "RATE_BUDGET_DEFERRED");
});

test("a dead cache writer and interrupted publication never provide an incomplete window", async t => {
  const directory = await mkdtemp(join(tmpdir(), "aster-shared-restart-"));
  t.after(() => rm(directory, { recursive: true, force: true }));
  const key = createHash("sha256").update(JSON.stringify([request.baseUrl, request.symbol, width, startTime, endTime])).digest("hex");
  const path = join(directory, key + ".json"), lock = path + ".lock";
  await mkdir(lock);
  await writeFile(join(lock, "owner.json"), JSON.stringify({
    schema: "disdex-aster-rate-budget-lock/v1", pid: 2_147_483_647, createdAt: Date.now() - 60_000, token: "old",
  }));
  await writeFile(path, "partial");
  const old = new Date(Date.now() - 60_000);
  await utimes(lock, old, old);
  await assert.rejects(shareAsterClosedKlines(request, async () => {
    throw new Error("mock upstream unavailable");
  }, { directory, now: () => endTime + 2 }), /mock upstream unavailable/);
  assert.deepEqual(await shareAsterClosedKlines(request, async () => rows, {
    directory, now: () => endTime + 2,
  }), rows);
});

test("optional reservations preserve one shared pacing cursor and leave room for protection", async t => {
  const directory = await mkdtemp(join(tmpdir(), "aster-shared-reserve-"));
  t.after(() => rm(directory, { recursive: true, force: true }));
  const base = { path: join(directory, "budget.json"), minIntervalMs: 50, maxQueueMs: 5000, nowMs: startTime };
  let low = 0;
  for (; low < 60; low++) {
    try { await reserveAsterGlobalRateSlot({ ...base, priority: "MARKET_DATA", reserveSafetyCapacity: true }); }
    catch (error) { assert.match(String(error), /ASTER_GLOBAL_RATE_BUDGET_SATURATED/); break; }
  }
  assert.ok(low < 60);
  const reconciliation = await reserveAsterGlobalRateSlot({ ...base, priority: "RECONCILIATION", reserveSafetyCapacity: true });
  const protective = await reserveAsterGlobalRateSlot({ ...base, priority: "PROTECTIVE", reserveSafetyCapacity: true });
  assert.equal(protective.permitAt, reconciliation.nextAllowedAt);
  const reverted = await reserveAsterGlobalRateSlot({ ...base, priority: "MARKET_DATA", reserveSafetyCapacity: false });
  assert.equal(reverted.permitAt, protective.nextAllowedAt);
});

test("only the history timer moves to a bounded slot away from candle closes", async () => {
  const unit = await readFile("deploy/systemd/aster-trade-history-git-sync.timer.d/50-aster-background-phase.conf", "utf8");
  assert.match(unit, /^OnUnitActiveSec=$/m);
  assert.match(unit, /^OnCalendar=\*-\*-\* \*:03\/5:17 UTC$/m);
  assert.match(unit, /^RandomizedDelaySec=10s$/m);
  assert.match(unit, /^Persistent=false$/m);
});

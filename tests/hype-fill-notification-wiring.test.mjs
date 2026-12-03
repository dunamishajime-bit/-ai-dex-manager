import test from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";

const WIRING = "scripts/ops/root/disdex-current-runtime-wiring";
const HYPE_UNIT = "ops/systemd/disdex-hype-long@.service";

function generatedHypeOperatorBlock(source) {
  const marker = 'write_atomic "$HYPE_OPERATOR_ENV_FILE"';
  const start = source.indexOf(marker);
  assert.ok(start >= 0, "HYPE operator environment writer is missing");
  const end = source.indexOf('"\r\n\r\n', start) >= 0
    ? source.indexOf('"\r\n\r\n', start)
    : source.indexOf('"\n\n', start);
  assert.ok(end > start, "HYPE operator environment writer is not terminated");
  return source.slice(start, end);
}

test("HYPE operator environment carries the shared trade-fill notification contract", async () => {
  const source = await readFile(WIRING, "utf8");
  const block = generatedHypeOperatorBlock(source);

  assert.match(block, /DISDEX_TRADE_FILL_NOTIFICATION_ENABLED=true/);
  assert.match(block, /DISDEX_TRADE_FILL_NOTIFICATION_MODE=live/);
  assert.match(block, /DISDEX_TRADE_FILL_NOTIFICATION_SPOOL_PATH=\$\{SHARED_ROOT\}\/trade-fill-notifications\/inbox\.jsonl/);
  assert.match(block, /DISDEX_TRADE_FILL_STRATEGY_ID=HYPE_LONG/);
});

test("HYPE keeps an explicit strategy identity for fill attribution", async () => {
  const source = await readFile(WIRING, "utf8");
  const block = generatedHypeOperatorBlock(source);
  assert.match(block, /DISDEX_TRADE_FILL_STRATEGY_ID=HYPE_LONG/);
});

test("HYPE unit loads the SHA-pinned operator environment after the shared contract", async () => {
  const unit = await readFile(HYPE_UNIT, "utf8");
  const shared = unit.indexOf("EnvironmentFile=-/etc/disdex/current-runtime/%i.env");
  const operator = unit.indexOf("EnvironmentFile=-/etc/disdex/current-runtime/%i.hype-operator.env");
  assert.ok(shared >= 0, "HYPE unit must load the shared runtime contract");
  assert.ok(operator > shared, "HYPE operator environment must override the shared contract");
  for (const line of [
    "ExecStartPre=/usr/bin/test -r /etc/disdex/current-runtime/%i.hype-operator.env",
    "ExecStartPre=/usr/bin/grep -Fxq DISDEX_TRADE_FILL_NOTIFICATION_ENABLED=true /etc/disdex/current-runtime/%i.hype-operator.env",
    "ExecStartPre=/usr/bin/grep -Fxq DISDEX_TRADE_FILL_NOTIFICATION_MODE=live /etc/disdex/current-runtime/%i.hype-operator.env",
    "ExecStartPre=/usr/bin/grep -Fxq DISDEX_TRADE_FILL_NOTIFICATION_SPOOL_PATH=/var/lib/disdex/shared/trade-fill-notifications/inbox.jsonl /etc/disdex/current-runtime/%i.hype-operator.env",
    "ExecStartPre=/usr/bin/grep -Fxq DISDEX_TRADE_FILL_STRATEGY_ID=HYPE_LONG /etc/disdex/current-runtime/%i.hype-operator.env",
  ]) {
    assert.match(unit, new RegExp(line.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")));
  }
});


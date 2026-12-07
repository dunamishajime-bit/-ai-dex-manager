import assert from "node:assert/strict";
import { test } from "node:test";
import { claimNewFilterPasses } from "../lib/hp-filter-fanfare";
import type { FlowEvent } from "../lib/hp-operation-summary";

const start = 1_900_000_000_000;
function signal(id: string, seconds: number, fields: Partial<FlowEvent> = {}): FlowEvent {
  return { id, logic: "IDLE", symbol: "TAOUSDT", side: "SHORT", kind: "SIGNAL",
    at: new Date(start + 1000 * seconds).toISOString(), pnl: null, signalAt: null, reason: null, ...fields };
}

test("only new confirmed live filter-pass events request a fanfare", () => {
  const seen = new Map<string, number>();
  const events = [signal("before", -2), signal("new", 7), signal("new", 7),
    signal("skip", 8, { kind: "SKIPPED" }), signal("entry", 9, { kind: "ENTRY_FILL" }),
    signal("exit", 9, { kind: "EXIT_FILL" }), signal("legacy", 9, { logic: "V12" }),
    signal("unknown", 9, { logic: "UNATTRIBUTED" }), signal("future", 61)];
  assert.deepEqual(claimNewFilterPasses(events, seen, start, start + 15_000).map(row => row.id), ["new"]);
  assert.equal(claimNewFilterPasses(events, seen, start, start + 30_000).length, 0);
});

test("fresh events are handled once in event-time order", () => {
  const seen = new Map<string, number>();
  const e = [signal("last", 22), signal("first", 17, { logic: "V4" }), signal("expired", 1)];
  assert.deepEqual(claimNewFilterPasses(e, seen, start, start + 105_000).map(row => row.id), ["first", "last"]);
  assert.equal(claimNewFilterPasses(e, seen, start, start + 106_000).length, 0);
});

test("a reload or re-enable does not replay an event from an earlier session", () => {
  const beforeReload = signal("earlier", 9);
  assert.deepEqual(claimNewFilterPasses([beforeReload], new Map(), start + 15_000, start + 17_000), []);
});

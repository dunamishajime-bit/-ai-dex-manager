// Offline only: all delivery is injected and transport imports fail closed.
// Run with Node >= 22.15; no installed transport packages are needed:
// node --experimental-strip-types --test scripts/trade-fill-notification-consumer-selftest.mjs
import assert from "node:assert/strict";
import { mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import { registerHooks } from "node:module";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";

const deniedTransport = "export default new Proxy({}, {get(){throw Error('OFFLINE_TEST_TRANSPORT_FORBIDDEN')}})";
registerHooks({
    resolve(specifier, context, nextResolve) {
        if (specifier === "@sendgrid/mail" || specifier === "nodemailer") {
            return { url: `data:text/javascript,${encodeURIComponent(deniedTransport)}`, shortCircuit: true };
        }
        return nextResolve(specifier, context);
    },
});

const {
    buildTradeFillNotificationEvent,
    isConfirmedTradeFill,
    processTradeFillNotificationSpool,
    renderTradeFillEmail,
    tradeFillNotificationKey,
} = await import("../lib/trade-fill-notification.ts");

const LEGACY_STRATEGY = "V12_X1.00_ALL";
const FET_STRATEGY = "FET_BRK48_RESIDUAL";
const SENT_AT = "2026-11-13T00:00:00.000Z";

function event(overrides = {}) {
    return {
        schemaVersion: 1,
        strategyId: LEGACY_STRATEGY,
        eventType: "EXIT_FILL",
        symbol: "FETUSDT",
        side: "SELL",
        reduceOnly: true,
        status: "FILLED",
        requestId: "fet-stop-0123456789abcdef012345",
        orderId: "offline-order-1",
        clientOrderId: "fet-stop-0123456789abcdef012345",
        executedQuantity: 12,
        averagePrice: 0.25,
        quoteQuantity: 3,
        executedAt: "2026-12-08T00:00:00.000Z",
        reason: "V12_PROTECTION_FILL_RECONCILED",
        metadata: undefined,
        ...overrides,
    };
}

function record(item) {
    return {
        sentAt: SENT_AT,
        strategyId: item.strategyId,
        eventType: item.eventType,
        symbol: item.symbol,
    };
}

function line(item) { return JSON.stringify(item) + "\n"; }

async function fixture(run) {
    const root = await mkdtemp(join(tmpdir(), "disdex-fill-consumer-offline-"));
    const paths = {
        spoolPath: join(root, "inbox.jsonl"),
        statePath: join(root, "state.json"),
        lockPath: join(root, "notifier.lock"),
    };
    const readState = async () => JSON.parse(await readFile(paths.statePath, "utf8"));
    const writeState = async (state) => writeFile(paths.statePath, JSON.stringify(state) + "\n", "utf8");
    const process = (send) => processTradeFillNotificationSpool({ ...paths, env: {}, send });
    try { await run({ ...paths, readState, writeState, process }); }
    finally { await rm(root, { recursive: true, force: true }); }
}

test("known FET protection fill is corrected only for delivery and keeps both dedupe identities", async () => {
    await fixture(async ({ spoolPath, readState, process }) => {
        const raw = event();
        const original = line(raw);
        await writeFile(spoolPath, original, "utf8");
        const delivered = [];
        const result = await process(async (item) => { delivered.push(item); });
        const canonical = { ...raw, strategyId: FET_STRATEGY };
        assert.deepEqual(delivered, [canonical]);
        assert.equal(await readFile(spoolPath, "utf8"), original);
        assert.equal(raw.strategyId, LEGACY_STRATEGY);
        assert.match(renderTradeFillEmail(delivered[0]).subject, /FET_BRK48_RESIDUAL｜決済｜FETUSDT/);
        const state = await readState();
        assert.equal(state.schemaVersion, 1);
        assert.equal(state.offset, original.length);
        assert.ok(state.sent[tradeFillNotificationKey(raw)]);
        assert.ok(state.sent[tradeFillNotificationKey(canonical)]);
        assert.deepEqual(result, { sent: 1, skipped: 0, pending: false, offset: original.length });
    });
});

test("unrelated V12, manual FET, other order kinds and malformed CID lookalikes retain their strategy", async () => {
    const variants = [
        { strategyId: "V12_V4" },
        { strategyId: "UNKNOWN_STRATEGY" },
        { symbol: "BTCUSDT" },
        { side: "BUY" },
        { reduceOnly: false },
        { eventType: "ENTRY_FILL" },
        { eventType: "FILL" },
        { reason: "MANUAL_EXIT" },
        { reason: "" },
        { clientOrderId: "v12-stop-0123456789abcdef012345" },
        { clientOrderId: "fet-entry-0123456789abcdef012345" },
        { clientOrderId: "fet-exit-0123456789abcdef012345" },
        { clientOrderId: "fet-stop-manual" },
        { clientOrderId: "fet-stop-0123456789abcdef01234" },
        { clientOrderId: "fet-stop-0123456789abcdef0123456" },
        { clientOrderId: "fet-stop-0123456789ABCDEF012345" },
        { clientOrderId: "fet-stop-0123456789abcdef01234g" },
        { clientOrderId: "prefix-fet-stop-0123456789abcdef012345" },
    ];
    await fixture(async ({ spoolPath, process }) => {
        const inputs = variants.map((overrides, index) => event({ orderId: `unrelated-${index}`, ...overrides }));
        await writeFile(spoolPath, inputs.map(line).join(""), "utf8");
        const delivered = [];
        await process(async (item) => { delivered.push(item); });
        assert.equal(delivered.length, inputs.length);
        for (let i = 0; i < inputs.length; i++) {
            assert.equal(delivered[i].strategyId, inputs[i].strategyId, JSON.stringify(variants[i]));
        }
    });
});

test("a raw legacy sent key suppresses replay and preserves the old receipt while adding its canonical alias", async () => {
    await fixture(async ({ spoolPath, writeState, readState, process }) => {
        const raw = event();
        const canonical = { ...raw, strategyId: FET_STRATEGY };
        const rawKey = tradeFillNotificationKey(raw);
        const canonicalKey = tradeFillNotificationKey(canonical);
        await writeFile(spoolPath, line(raw), "utf8");
        await writeState({ schemaVersion: 1, offset: 0, sent: { [rawKey]: record(raw) } });
        const result = await process(async () => assert.fail("an already sent legacy event must not be mailed again"));
        const state = await readState();
        assert.equal(result.sent, 0);
        assert.equal(result.skipped, 1);
        assert.deepEqual(state.sent[rawKey], record(raw));
        assert.equal(state.sent[canonicalKey].sentAt, SENT_AT);
        assert.equal(state.offset, line(raw).length);
    });
});

test("a canonical sent key suppresses a raw legacy event and keeps rollback-compatible identity", async () => {
    await fixture(async ({ spoolPath, writeState, readState, process }) => {
        const raw = event();
        const canonical = { ...raw, strategyId: FET_STRATEGY };
        const rawKey = tradeFillNotificationKey(raw);
        const canonicalKey = tradeFillNotificationKey(canonical);
        await writeFile(spoolPath, line(raw), "utf8");
        await writeState({ schemaVersion: 1, offset: 0, sent: { [canonicalKey]: record(canonical) } });
        const result = await process(async () => assert.fail("canonical delivery already happened"));
        const state = await readState();
        assert.equal(result.skipped, 1);
        assert.equal(state.sent[rawKey].sentAt, SENT_AT);
        assert.deepEqual(state.sent[canonicalKey], record(canonical));
    });
});

test("a canonical recovery event finds a pre-upgrade legacy receipt even when the old line is behind the offset", async () => {
    await fixture(async ({ spoolPath, writeState, readState, process }) => {
        const raw = event();
        const canonical = { ...raw, strategyId: FET_STRATEGY, reason: "SIGNED_FILL_RECOVERY" };
        const prefix = line(raw);
        await writeFile(spoolPath, prefix + line(canonical), "utf8");
        await writeState({ schemaVersion: 1, offset: prefix.length, sent: { [tradeFillNotificationKey(raw)]: record(raw) } });
        const result = await process(async () => assert.fail("old raw receipt must also cover canonical recovery"));
        const state = await readState();
        assert.equal(result.sent, 0);
        assert.equal(result.skipped, 1);
        assert.ok(state.sent[tradeFillNotificationKey(canonical)]);
        assert.equal(state.offset, (prefix + line(canonical)).length);
    });
});

test("raw and canonical duplicate lines send only once across worker restarts", async () => {
    await fixture(async ({ spoolPath, readState, process }) => {
        const raw = event();
        const canonical = { ...raw, strategyId: FET_STRATEGY, reason: "SIGNED_FILL_RECOVERY" };
        const contents = line(raw) + line(canonical);
        await writeFile(spoolPath, contents, "utf8");
        const sent = [];
        const first = await process(async (item) => { sent.push(item); });
        assert.equal(first.sent, 1);
        assert.equal(first.skipped, 1);
        await writeFile(spoolPath, contents + line(canonical) + line(raw), "utf8");
        const second = await process(async (item) => { sent.push(item); });
        assert.equal(second.sent, 0);
        assert.equal(second.skipped, 2);
        assert.equal(sent.length, 1);
        assert.equal(sent[0].strategyId, FET_STRATEGY);
        assert.equal(Object.keys((await readState()).sent).length, 2);
    });
});

test("version-1 UTF-16 offsets and incomplete trailing records are preserved", async () => {
    await fixture(async ({ spoolPath, writeState, readState, process }) => {
        const previous = event({ symbol: "BTCUSDT", clientOrderId: "v12-stop-previous", reason: "前回の決済📬" });
        const raw = event();
        const prefix = line(previous);
        const partial = line(event({ orderId: "later" })).slice(0, 40);
        assert.notEqual(prefix.length, Buffer.byteLength(prefix, "utf8"));
        await writeFile(spoolPath, prefix + line(raw) + partial, "utf8");
        await writeState({ schemaVersion: 1, offset: prefix.length, sent: { [tradeFillNotificationKey(previous)]: record(previous) } });
        const sent = [];
        const result = await process(async (item) => { sent.push(item); });
        assert.equal(sent.length, 1);
        assert.equal(sent[0].strategyId, FET_STRATEGY);
        assert.equal(result.pending, true);
        assert.equal(result.offset, (prefix + line(raw)).length);
        const state = await readState();
        assert.equal(state.schemaVersion, 1);
        assert.equal(state.offset, result.offset);
        assert.deepEqual(state.sent[tradeFillNotificationKey(previous)], record(previous));
    });
});

test("a rejected delivery records neither identity nor progress and retries the canonical event", async () => {
    await fixture(async ({ spoolPath, lockPath, readState, process }) => {
        const raw = event();
        await writeFile(spoolPath, line(raw), "utf8");
        let attempts = 0;
        await assert.rejects(process(async (item) => {
            attempts++;
            assert.equal(item.strategyId, FET_STRATEGY);
            throw Error("offline injected provider rejection");
        }), /offline injected provider rejection/);
        const failed = await readState();
        assert.equal(failed.offset, 0);
        assert.deepEqual(failed.sent, {});
        await assert.rejects(readFile(lockPath), { code: "ENOENT" });
        const result = await process(async (item) => {
            attempts++;
            assert.equal(item.strategyId, FET_STRATEGY);
        });
        assert.equal(result.sent, 1);
        assert.equal(attempts, 2);
        const committed = await readState();
        assert.ok(committed.sent[tradeFillNotificationKey(raw)]);
        assert.ok(committed.sent[tradeFillNotificationKey({ ...raw, strategyId: FET_STRATEGY })]);
        const replay = await process(async () => assert.fail("successful retry must be durable"));
        assert.equal(replay.sent, 0);
    });
});

test("a later provider failure preserves earlier success and retries only the unsent fill", async () => {
    await fixture(async ({ spoolPath, readState, process }) => {
        const first = event({ symbol: "BTCUSDT", clientOrderId: "v12-stop-first", orderId: "first" });
        const second = event();
        await writeFile(spoolPath, line(first) + line(second), "utf8");
        const accepted = [];
        await assert.rejects(process(async (item) => {
            if (item.orderId === second.orderId) throw Error("offline second rejection");
            accepted.push(item.orderId);
        }), /offline second rejection/);
        const failed = await readState();
        assert.equal(failed.offset, line(first).length);
        assert.deepEqual(Object.keys(failed.sent), [tradeFillNotificationKey(first)]);
        const retried = await process(async (item) => { accepted.push(item.orderId); });
        assert.equal(retried.sent, 1);
        assert.deepEqual(accepted, ["first", second.orderId]);
    });
});

test("partial and completed quantities remain separate fill facts after canonicalization", async () => {
    await fixture(async ({ spoolPath, process }) => {
        const partial = event({ status: "PARTIALLY_FILLED", executedQuantity: 6, quoteQuantity: 1.5 });
        const complete = event();
        await writeFile(spoolPath, line(partial) + line(complete), "utf8");
        const sent = [];
        const result = await process(async (item) => { sent.push(item); });
        assert.equal(result.sent, 2);
        assert.deepEqual(sent.map((item) => [item.strategyId, item.status, item.executedQuantity]), [
            [FET_STRATEGY, "PARTIALLY_FILLED", 6],
            [FET_STRATEGY, "FILLED", 12],
        ]);
    });
});

test("zero quantity, rejected and new orders are never confirmed fills", () => {
    assert.equal(isConfirmedTradeFill(event()), true);
    assert.equal(isConfirmedTradeFill(event({ status: "PARTIALLY_FILLED" })), true);
    for (const input of [
        event({ executedQuantity: 0 }), event({ status: "NEW" }), event({ status: "REJECTED" }),
        event({ status: "CANCELED", executedQuantity: 0 }), event({ status: "EXPIRED", executedQuantity: 0 }),
        event({ status: "CANCELED", executedQuantity: -1 }), event({ status: "EXPIRED_IN_MATCH" }),
    ]) {
        assert.equal(isConfirmedTradeFill(input), false);
        assert.throws(() => buildTradeFillNotificationEvent(input), /Only a confirmed non-zero fill/);
    }
});

test("canceled and expired orders with actual fills retain their raw status and disclose partial execution", async () => {
    for (const [status, explanation] of [["CANCELED", "取消までの部分約定"], ["EXPIRED", "失効までの部分約定"]]) {
        await fixture(async ({ spoolPath, readState, process }) => {
            const input = event({ status, executedQuantity: 6, quoteQuantity: 1.5 });
            assert.equal(isConfirmedTradeFill(input), true);
            const built = buildTradeFillNotificationEvent(input, { strategyId: LEGACY_STRATEGY, reason: input.reason });
            assert.equal(built.status, status);
            await writeFile(spoolPath, line(built), "utf8");
            const sent = [];
            const result = await process(async (item) => { sent.push(item); });
            assert.equal(result.sent, 1);
            assert.equal(sent[0].strategyId, FET_STRATEGY);
            assert.equal(sent[0].status, status);
            assert.equal(sent[0].executedQuantity, 6);
            const payload = renderTradeFillEmail(sent[0]);
            assert.ok(payload.text.includes(status));
            assert.ok(payload.text.includes(explanation));
            assert.ok(payload.html.includes(status));
            assert.ok(payload.html.includes(explanation));
            assert.ok((await readState()).sent[tradeFillNotificationKey(built)]);
        });
    }
});

test("a canceled partial fill stays pending after delivery rejection and is retried without rewriting status", async () => {
    await fixture(async ({ spoolPath, readState, process }) => {
        const input = event({ status: "CANCELED", executedQuantity: 6, quoteQuantity: 1.5 });
        await writeFile(spoolPath, line(input), "utf8");
        await assert.rejects(process(async (item) => {
            assert.equal(item.status, "CANCELED");
            throw Error("offline canceled-fill rejection");
        }), /offline canceled-fill rejection/);
        assert.deepEqual(await readState(), { schemaVersion: 1, offset: 0, sent: {} });
        const result = await process(async (item) => {
            assert.equal(item.status, "CANCELED");
            assert.equal(item.strategyId, FET_STRATEGY);
        });
        assert.equal(result.sent, 1);
    });
});

test("unconfirmed spool records stop before send and before cursor advancement", async () => {
    for (const input of [event({ status: "NEW" }), event({ status: "CANCELED", executedQuantity: 0 })]) {
        await fixture(async ({ spoolPath, readState, process }) => {
            await writeFile(spoolPath, line(input), "utf8");
            await assert.rejects(process(async () => assert.fail("unconfirmed record cannot be mailed")), /invalid or unconfirmed event/);
            assert.deepEqual(await readState(), { schemaVersion: 1, offset: 0, sent: {} });
        });
    }
});

test("legacy alias additions respect the existing 2000-key sent-state bound", async () => {
    await fixture(async ({ spoolPath, writeState, readState, process }) => {
        const raw = event();
        const sent = { [tradeFillNotificationKey(raw)]: record(raw) };
        for (let index = 1; index < 2000; index++) sent[index.toString(16).padStart(64, "0")] = record(raw);
        await writeFile(spoolPath, line(raw), "utf8");
        await writeState({ schemaVersion: 1, offset: 0, sent });
        await process(async () => assert.fail("old delivery must not be repeated"));
        const state = await readState();
        assert.equal(Object.keys(state.sent).length, 2000);
        assert.deepEqual(state.sent, sent);
    });
});

test("alias-only migration at capacity cannot evict another already-sent fill awaiting replay", async () => {
    for (const canonical of [false, true]) {
        await fixture(async ({ spoolPath, writeState, readState, process }) => {
            const oldest = event({ orderId: "oldest-receipt" });
            const newest = event({ orderId: "newest-receipt", clientOrderId: "fet-stop-abcdef0123456789abcdef" });
            const sent = { [tradeFillNotificationKey(oldest)]: record(oldest) };
            for (let index = 1; index < 1999; index++) sent[index.toString(16).padStart(64, "0")] = record(oldest);
            sent[tradeFillNotificationKey(newest)] = record(newest);
            const replay = [newest, oldest].map((item) => canonical
                ? { ...item, strategyId: FET_STRATEGY, reason: "SIGNED_FILL_RECOVERY" } : item);
            await writeFile(spoolPath, replay.map(line).join(""), "utf8");
            await writeState({ schemaVersion: 1, offset: 0, sent });
            const result = await process(async () => assert.fail("alias-only work cannot discard another fill's sole receipt"));
            assert.equal(result.sent, 0);
            assert.equal(result.skipped, 2);
            assert.deepEqual((await readState()).sent, sent);
        });
    }
});

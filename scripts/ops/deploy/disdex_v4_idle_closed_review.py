"""Reconcile the exact IDLE false ownership review after Q102 closes RENDER."""
import json
import os
import stat
from pathlib import Path
import re
import subprocess

from disdex_aster_capacity_recovery_files import read_known_file, restore_one
from disdex_h48_stop8_permit_renewal import RenewalUnsettled
import disdex_runner_scoped_order_enable as gate


IDLE_SCOPE = "IDLE_PRIORITY_SHORT"
Q102_SCOPE = "QUALITY102_CAUSAL_V1"
IDLE = Path("/var/lib/disdex/idle-priority/state.json")
Q102 = Path("/var/lib/disdex/quality102-causal-v1/state.json")
PENDING = Path("/var/lib/disdex/shared/pending-exposure.json")
BOOK = Path("/var/lib/disdex/shared/stable4-live/private-book.json")
SYMBOL = "RENDERUSDT"
REVIEW = "IDLE_STATE_POSITION_MISMATCH:" + SYMBOL
PLAN_FIELDS = {
    "idleSourceSha", "idleStateSha256", "q102SourceSha", "closeClientSha256",
    "closeOrderIdSha256", "closeAt", "entryAt", "entryReservationUpdatedAt",
}
SIGNED_READ_MAX_MS = 180_000

ORDER_QUERY = r"""
const fs = require('node:fs');
const { AsterV3Client } = require('./lib/aster-v3-client.ts');
const { createHash } = require('node:crypto');
const digest = value => createHash('sha256').update(String(value)).digest('hex');
const { entry, exit, entryAt, closeAt } = JSON.parse(fs.readFileSync(0, 'utf8'));
const symbol = 'RENDERUSDT';
const client = new AsterV3Client({
  baseUrl: process.env.ASTER_FUTURES_BASE_URL,
  userAddress: process.env.ASTER_USER_ADDRESS,
  privateKey: process.env.ASTER_API_PRIVATE_KEY,
  requestTimeoutMs: 10000,
  readOnlyRateLimitMaxRetries: 0,
  fetchImpl: (url, init) => {
    const target = new URL(url);
    if (init?.method !== 'GET' || init.body || target.origin !== 'https://fapi.asterdex.com' ||
        !['/fapi/v3/time', '/fapi/v3/order', '/fapi/v3/userTrades'].includes(target.pathname)) {
      throw Error('NON_GET_REJECTED');
    }
    return fetch(url, {...init, redirect: 'error'});
  },
});
if (!client.hasTradingCredentials()) throw Error('CREDENTIALS_MISSING');
const sameId = (value, exact) =>
  (typeof value === 'string' || Number.isSafeInteger(value)) && String(value) === exact;
function matchesOrder(order, historical, side, reduceOnly) {
  return order.symbol === symbol && order.clientOrderId === historical.clientOrderId &&
    sameId(order.orderId, historical.orderId) && order.status === 'FILLED' &&
    order.positionSide === 'BOTH' && order.side === side && order.reduceOnly === reduceOnly &&
    Number(order.executedQty) > 0 && Number(order.executedQty) === Number(order.origQty);
}
async function main() {
  const opening = await client.getOrder(symbol, entry.clientOrderId);
  const closing = await client.getOrder(symbol, exit.clientOrderId);
  const trades = await client.getUserTrades(symbol, {startTime: Math.max(1, entryAt - 30000), endTime: closeAt + 30000, limit: 1000});
  const fills = (historical, at, side, expectedQuantity) =>
    trades.filter(row => sameId(row.orderId, historical.orderId) && row.symbol === symbol &&
      row.positionSide === 'BOTH' && row.side === side && row.time === at &&
      Number(row.qty) === expectedQuantity);
  const quantity = Number(closing.executedQty);
  if (!matchesOrder(opening, entry, 'SELL', false) || !matchesOrder(closing, exit, 'BUY', true) ||
      closing.updateTime !== closeAt || Number(opening.executedQty) !== quantity || trades.length !== 2 ||
      fills(entry, entryAt, 'SELL', quantity).length !== 1 || fills(exit, closeAt, 'BUY', quantity).length !== 1) {
    throw Error('HISTORICAL_ROUND_TRIP_NOT_PROVED');
  }
  process.stdout.write(JSON.stringify({closeOrderIdSha256: digest(closing.orderId), closeAt}));
}
main().catch(() => { process.exitCode = 1; });
"""


def validate_plan(proof):
    gate.require(isinstance(proof, dict) and proof.keys() == PLAN_FIELDS
                 and all(gate.SHA_RE.fullmatch(str(proof[key])) for key in ("idleSourceSha", "q102SourceSha"))
                 and all(gate.SHA256_RE.fullmatch(str(proof[key])) for key in
                         ("idleStateSha256", "closeClientSha256", "closeOrderIdSha256"))
                 and all(type(proof[key]) is int for key in ("closeAt", "entryAt", "entryReservationUpdatedAt"))
                 and 0 < proof["entryAt"] <= proof["entryReservationUpdatedAt"] < proof["closeAt"]
                 and proof["closeAt"] - proof["entryAt"] < 7 * 86_400_000 - 60_000,
                 "V4_IDLE_CLOSED_REVIEW_PLAN_INVALID")


def validate_review(proof, idle, idle_raw, q102, pending, now):
    validate_plan(proof)
    gate.require(idle.get("schema") == "disdex-idle-priority-state/v2"
                 and idle.get("runtimeSha") == proof["idleSourceSha"]
                 and idle.get("positions") == [] and idle.get("pending") is None,
                 "V4_IDLE_REVIEW_HAS_LOCAL_EXPOSURE")
    if idle.get("manualReview") is None:
        # Another authorized recovery already reconciled it. Never write again.
        return None
    gate.require(idle.get("manualReview") == REVIEW
                 and gate.sha256(idle_raw) == proof["idleStateSha256"]
                 and type(idle.get("updatedAt")) is int
                 and 0 < proof["entryReservationUpdatedAt"] <= idle["updatedAt"] < proof["closeAt"] <= now,
                 "V4_IDLE_REVIEW_BASELINE_CHANGED")
    gate.require(q102.get("version") == 1 and q102.get("strategyId") == Q102_SCOPE
                 and q102.get("mode") == "LIVE" and q102.get("runtimeCommitSha") == proof["q102SourceSha"]
                 and q102.get("initialDaemonReconciliation", {}).get("runtimeCommitSha") == proof["q102SourceSha"]
                 and all(q102.get(k) is None for k in ("position", "pending", "pendingOrder",
                                                      "manualReview", "manualReviewReason", "executionReview"))
                 and not q102.get("bootstrapRequired") and type(q102.get("lastReconciledAt")) is int
                 and proof["closeAt"] <= q102["lastReconciledAt"] <= now,
                 "V4_IDLE_Q102_CLOSE_NOT_RECONCILED")
    rows = pending.get("entries")
    time = pending.get("updatedAt")
    gate.require(pending.get("schema") == "disdex-pending-exposure/v1"
                 and pending.get("accountScope") == "ASTER_FUTURES" and type(time) is int
                 and 0 <= now - time <= SIGNED_READ_MAX_MS and isinstance(rows, list)
                 and all(isinstance(row, dict) and row.get("status") == "RELEASED" for row in rows),
                 "V4_IDLE_PENDING_REGISTRY_NOT_PROVED_FLAT")
    related = [row for row in rows if row.get("symbol") == SYMBOL
               and row.get("updatedAt") == proof["entryReservationUpdatedAt"]]
    gate.require(len(related) == 1 and related[0].get("strategyId") == Q102_SCOPE
                 and related[0].get("side") == "SHORT", "V4_IDLE_RENDER_OWNER_UNPROVED")
    return True


def read_historical_book():
    gate.require(BOOK.resolve() == BOOK, "V4_IDLE_HISTORICAL_BOOK_UNTRUSTED")
    fd = os.open(BOOK, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        meta = os.fstat(stream.fileno())
        gate.require(stat.S_ISREG(meta.st_mode) and meta.st_uid == meta.st_gid == 1000
                     and not meta.st_mode & 0o007 and 0 < meta.st_size <= 8_000_000,
                     "V4_IDLE_HISTORICAL_BOOK_UNTRUSTED")
        raw = stream.read(meta.st_size + 1)
    gate.require(len(raw) == meta.st_size, "V4_IDLE_HISTORICAL_BOOK_CHANGED")
    return json.loads(raw)


def historical_orders(proof, book):
    """Use the exact historical book rows, independent of Q102's current cursor."""
    validate_plan(proof)
    gate.require(book.get("schema") == "stable4-live-private-book/v1"
                 and isinstance(book.get("orders"), dict) and isinstance(book.get("fills"), dict),
                 "V4_IDLE_HISTORICAL_BOOK_INVALID")
    orders = [row for row in book["orders"].values()
              if row.get("runner") == "Q102" and row.get("symbol") == SYMBOL
              and isinstance(row.get("orderId"), str) and re.fullmatch(r"[1-9][0-9]{0,24}", row["orderId"])
              and isinstance(row.get("clientOrderId"), str)]
    entries = {str(fill.get("orderId")) for fill in book["fills"].values()
               if fill.get("symbol") == SYMBOL and fill.get("side") == "SELL"
               and fill.get("time") == proof["entryAt"]}
    opening = [row for row in orders if row["orderId"] in entries and row.get("reduceOnly") is False
               and re.fullmatch(r"q102v1-entry-[a-f0-9]{23}", row["clientOrderId"])]
    closing = [row for row in orders if row.get("reduceOnly") is True
               and re.fullmatch(r"q102v1-exit-[a-f0-9]{24}", row["clientOrderId"])
               and gate.sha256(row["orderId"].encode()) == proof["closeOrderIdSha256"]
               and gate.sha256(row["clientOrderId"].encode()) == proof["closeClientSha256"]]
    gate.require(len(entries) == len(opening) == len(closing) == 1
                 and opening[0]["orderId"] != closing[0]["orderId"], "V4_IDLE_HISTORICAL_Q102_OWNERSHIP_UNPROVED")
    return {"entry": opening[0], "exit": closing[0], "entryAt": proof["entryAt"], "closeAt": proof["closeAt"]}


def signed_exit(release, history):
    env = (
        "set -ae; . /etc/disdex/disdex-v13d-v11eq-v96.env; "
        ". /etc/disdex/disdex-v12-pengu-v2-v52.env; . /etc/disdex/disdex-v12-v4.env; set +a; "
        "export DISDEX_ASTER_GLOBAL_RATE_BUDGET_PATH=/var/lib/disdex/shared/aster-rate-budget.json; "
        'exec /usr/bin/node --import tsx -e "$1"'
    )
    gate.wait_for_aster_rate_budget_quiet()
    proc = subprocess.run(["/bin/bash", "-c", env, "sh", ORDER_QUERY],
                          input=gate.canonical(history), cwd=release, capture_output=True, timeout=50)
    gate.require(proc.returncode == 0, "V4_IDLE_SIGNED_Q102_EXIT_GET_FAILED")
    return json.loads(proc.stdout)


def require_signed_flat_receipt(flat, now):
    # The signed account gate validates raw venue rows and mutation counters
    # before returning this smaller, typed flat-account receipt.
    gate.require(isinstance(flat, dict) and set(flat) == {"observedAt", "positions", "orders"}
                 and type(flat["observedAt"]) is int and 0 < flat["observedAt"] <= now
                 and now - flat["observedAt"] <= SIGNED_READ_MAX_MS
                 and type(flat["positions"]) is int and type(flat["orders"]) is int
                 and flat["positions"] == flat["orders"] == 0,
                 "V4_IDLE_SIGNED_FLATNESS_MISSING")


def verified_review(repair, flat):
    proof = repair.plan["idleClosedReview"]
    states = repair.confirm_safety()
    peers = {row["scope"]: row for row in repair.peers["runners"]}
    gate.require(peers[IDLE_SCOPE]["sha"] == proof["idleSourceSha"]
                 and peers[Q102_SCOPE]["sha"] == proof["q102SourceSha"]
                 and all(states[key]["OrderPermitCurrent"] for key in (IDLE_SCOPE, Q102_SCOPE)),
                 "V4_IDLE_OR_Q102_RUNTIME_CHANGED")
    metadata, idle = read_known_file(IDLE, 1000)
    _, q102 = read_known_file(Q102, 1000)
    _, pending = read_known_file(PENDING, 1000)
    gate.require(metadata and idle and q102 and pending, "V4_IDLE_REVIEW_FILES_MISSING")
    now = gate._now_ms()
    require_signed_flat_receipt(flat, now)
    state = json.loads(idle)
    if validate_review(proof, state, idle, json.loads(q102), json.loads(pending), now) is None:
        return None
    history = historical_orders(proof, read_historical_book())
    receipt = signed_exit(gate.RELEASE_ROOT / repair.transition.predecessor, history)
    gate.require(receipt == {key: proof[key] for key in ("closeAt", "closeOrderIdSha256")},
                 "V4_IDLE_Q102_SIGNED_EXIT_MISMATCH")
    return metadata, idle, state


def reconcile(repair, flat, directory, lease):
    verified = verified_review(repair, flat)
    if verified is None:
        return False
    metadata, raw, state = verified
    # Preserve the original timestamp, failure evidence and cooldowns. Only
    # the runner's next actual decision may advance the state timestamp.
    after = gate.canonical({**state, "manualReview": None})
    successor = {**metadata, "sha256": gate.sha256(after)}
    gate.install_exact(directory / "idle-review.before.json", raw, mode=0o400)
    lease.assert_held()
    repair.confirm_safety()
    gate.require(read_known_file(IDLE, 1000) == (metadata, raw),
                 "V4_IDLE_REVIEW_CHANGED_BEFORE_WRITE")
    try:
        restore_one(IDLE, after, metadata)
        gate.require(read_known_file(IDLE, 1000) == (successor, after),
                     "V4_IDLE_REVIEW_NOT_COMMITTED")
    except BaseException:
        try:
            current = read_known_file(IDLE, 1000)
            if current == (successor, after):
                restore_one(IDLE, raw, metadata)
            gate.require(read_known_file(IDLE, 1000) == (metadata, raw),
                         "V4_IDLE_REVIEW_NEEDS_RECONCILIATION")
        except BaseException as error:
            raise RenewalUnsettled("V4_IDLE_REVIEW_NEEDS_RECONCILIATION") from error
        raise
    return True

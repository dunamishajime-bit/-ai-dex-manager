"""Reconcile the exact IDLE false ownership review after Q102 closes RENDER."""
import json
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
SYMBOL = "RENDERUSDT"
REVIEW = "IDLE_STATE_POSITION_MISMATCH:" + SYMBOL
PLAN_FIELDS = {
    "idleSourceSha", "idleStateSha256", "q102SourceSha", "closeClientSha256",
    "closeOrderIdSha256", "closeAt", "entryReservationUpdatedAt",
}
SIGNED_READ_MAX_MS = 180_000

ORDER_QUERY = r"""
const { AsterV3Client } = require('./lib/aster-v3-client.ts');
const { createHash } = require('node:crypto');
const digest = value => createHash('sha256').update(String(value)).digest('hex');
const cid = process.argv[1];
if (!/^q102v1-exit-[a-f0-9]{24}$/.test(cid)) throw Error('CLOSE_ID_INVALID');
const client = new AsterV3Client({
  baseUrl: process.env.ASTER_FUTURES_BASE_URL,
  userAddress: process.env.ASTER_USER_ADDRESS,
  privateKey: process.env.ASTER_API_PRIVATE_KEY,
  requestTimeoutMs: 10000,
  readOnlyRateLimitMaxRetries: 0,
  fetchImpl: (url, init) => {
    if (init?.method !== 'GET') throw Error('NON_GET_REJECTED');
    return fetch(url, init);
  },
});
if (!client.hasTradingCredentials()) throw Error('CREDENTIALS_MISSING');
async function main() {
  const row = await client.getOrder('RENDERUSDT', cid);
  const id = row.orderId;
  if (!(typeof id === 'string' && /^[1-9][0-9]{0,20}$/.test(id) ||
        Number.isSafeInteger(id) && id > 0)) throw Error('CLOSE_ORDER_ID_INVALID');
  if (row.symbol !== 'RENDERUSDT' || row.clientOrderId !== cid ||
      row.positionSide !== 'BOTH' || row.side !== 'BUY' || row.status !== 'FILLED' ||
      row.reduceOnly !== true || !(Number(row.executedQty) > 0) ||
      Number(row.executedQty) !== Number(row.origQty)) throw Error('CLOSE_ORDER_NOT_SETTLED');
  process.stdout.write(JSON.stringify({closeOrderIdSha256:digest(id), closeAt:row.updateTime}));
}
main().catch(() => { process.exitCode = 1; });
"""


def validate_plan(proof):
    gate.require(isinstance(proof, dict) and proof.keys() == PLAN_FIELDS
                 and all(gate.SHA_RE.fullmatch(str(proof[key])) for key in ("idleSourceSha", "q102SourceSha"))
                 and all(gate.SHA256_RE.fullmatch(str(proof[key])) for key in
                         ("idleStateSha256", "closeClientSha256", "closeOrderIdSha256"))
                 and all(type(proof[key]) is int for key in ("closeAt", "entryReservationUpdatedAt"))
                 and 0 < proof["entryReservationUpdatedAt"] < proof["closeAt"],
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
    key = q102.get("lastCompletedIdempotencyKey", "")
    gate.require(isinstance(key, str) and re.fullmatch(r"[a-f0-9]{64}", key),
                 "V4_IDLE_Q102_CLOSE_KEY_INVALID")
    client_id = ("q102v1-exit-" + key)[:36]
    gate.require(gate.sha256(client_id.encode()) == proof["closeClientSha256"],
                 "V4_IDLE_Q102_CLOSE_KEY_CHANGED")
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
    return client_id


def signed_exit(release, client_id):
    env = (
        "set -ae; . /etc/disdex/disdex-v13d-v11eq-v96.env; "
        ". /etc/disdex/disdex-v12-pengu-v2-v52.env; . /etc/disdex/disdex-v12-v4.env; set +a; "
        "export DISDEX_ASTER_GLOBAL_RATE_BUDGET_PATH=/var/lib/disdex/shared/aster-rate-budget.json; "
        'exec /usr/bin/node --import tsx -e "$1" "$2"'
    )
    gate.wait_for_aster_rate_budget_quiet()
    proc = subprocess.run(["/bin/bash", "-c", env, "sh", ORDER_QUERY, client_id],
                          cwd=release, capture_output=True, timeout=30)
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
    cid = validate_review(proof, state, idle, json.loads(q102), json.loads(pending), now)
    if cid is None:
        return None
    receipt = signed_exit(gate.RELEASE_ROOT / repair.transition.predecessor, cid)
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

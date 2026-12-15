"""Reconcile the one signed APT close without changing a Runner service or its authority."""

import json
import re
import subprocess
import time

import disdex_runner_scoped_order_enable as gate
import disdex_stable4_pinned_boot_restore as boot
from disdex_aster_capacity_recovery_files import (
    capture_known_files, fingerprints, read_known_file, restore_known_files, restore_one,
)
from disdex_q102_dd_close_repair import (
    Q102_STATE, Q102DdRollbackUnsettled, exact_json, repair_account_lease,
)
from disdex_stable4_dd_trade_window_repair import (
    PLAN as WINDOW_PLAN, capture_preview, checked_release, pinned_unit, read_accounting_file, validate_continuity, writer_pid,
)
from disdex_stable4_dd_writer_repair import BASELINE, PROOF, RECOVERY, digest, root_bytes
from disdex_stable4_live_dd_prepare import BASE, STATE, UNIT, observe_writer, read_current_writer_unit, require, run


SCOPE = "QUALITY102_CAUSAL_V1"
PLAN = {
    "schema": "disdex-q102-apt-external-close-repair/v1",
    "q102SourceSha": "6d877bdf1dcc2543e89ebbc43d56b1f539630001",
    "q102OwnedStateSha256": "691f1b4149ba4eaca928d0ee47f9d689686624dfa6c1aaa18e4af7c9aa0c8884",
    "ownerCloseFillSha256": "0df9b7d7468ce29e0e1e2da56e2f0aa5af503cf825d53986b8ede2b67025e740",
    "ownerCloseAt": 1797349306750,
    "priorUnitSha256": "3e15bc871d640ea714b09becfc99e2bb9ace9ee3a2dde07743bc4dad06744398",
    "writerRuntimeSha": WINDOW_PLAN["writerRuntimeSha"],
    "priorProofSha256": WINDOW_PLAN["priorProofSha256"],
    "baselineSha256": WINDOW_PLAN["baselineSha256"],
    "bootPlanSha256": WINDOW_PLAN["bootPlanSha256"],
    "holdSha256": WINDOW_PLAN["holdSha256"],
    "v4PreviousRuntimeSha": WINDOW_PLAN["v4PreviousRuntimeSha"],
    "changesOrderAuthority": False,
    "restartsRunner": False,
    "resetsAccounting": False,
}
ZERO = {"ordersEnabled": False, "ordersSent": 0, "cancelsSent": 0, "positionChangesSent": 0}
LEDGER = STATE / "dd-ledger.json"
BOOK = STATE / "private-book.json"
SNAPSHOT_FILES = (Q102_STATE, PROOF)
ACCOUNTING_FILES = (BOOK, LEDGER)


WITNESS = r"""
const fs = require("node:fs");
const { AsterV3Client } = require("./lib/aster-v3-client.ts");
const { prepareQ102ExternalClose } = require("./lib/disdex-quality102-external-close.ts");

async function main() {
  const { state, sourceSha, expectedFillSha256 } = JSON.parse(fs.readFileSync(0, "utf8"));
  const client = new AsterV3Client({
    baseUrl: process.env.ASTER_FUTURES_BASE_URL,
    userAddress: process.env.ASTER_USER_ADDRESS,
    privateKey: process.env.ASTER_API_PRIVATE_KEY,
    requestTimeoutMs: 11000,
    readOnlyRateLimitMaxRetries: 0,
    fetchImpl: (path, init) => {
      const url = new URL(path);
      if (init?.method !== "GET" || init.body || url.origin !== "https://fapi.asterdex.com" ||
          !["time", "order", "userTrades", "positionRisk", "openOrders"].some(
            name => url.pathname === "/fapi/v3/" + name)) throw Error("Q102_EXTERNAL_CLOSE_GET_ONLY");
      return fetch(path, {...init, redirect: "error"});
    },
  });
  if (!client.hasTradingCredentials()) throw Error("Q102_EXTERNAL_CLOSE_CREDENTIALS_REQUIRED");
  const atMs = Date.now();
  const verified = await prepareQ102ExternalClose({state, client, sourceSha, atMs, expectedFillSha256});
  process.stdout.write(JSON.stringify({...verified, observedAt: atMs}));
}
main().catch(error => {
  const reason = error?.message;
  console.error(/^(?:Q102_EXTERNAL_CLOSE_[A-Z_]+|ASTER_GLOBAL_RATE_BUDGET_[A-Z_]+(?::\d+)?)$/.test(reason)
    ? reason : "Q102_EXTERNAL_CLOSE_SIGNED_READ_FAILED");
  process.exitCode = 1;
});
"""


def signed_apt_witness(release, state):
    shell = ('set -ae; . /etc/disdex/disdex-v13d-v11eq-v96.env; . /etc/disdex/disdex-v12-pengu-v2-v52.env; '
             '. /etc/disdex/disdex-v12-v4.env; set +a; '
             'export DISDEX_ASTER_GLOBAL_RATE_BUDGET_PATH=/var/lib/disdex/shared/aster-rate-budget.json; exec "$@"')
    args = ["/bin/bash", "-c", shell, "signed-apt-witness", "/usr/sbin/runuser", "-u", "deploy", "--",
            "/usr/bin/node", "--import", "tsx", "-e", WITNESS]
    inputs = {"state": state, "sourceSha": PLAN["q102SourceSha"],
              "expectedFillSha256": PLAN["ownerCloseFillSha256"]}
    result = subprocess.run(args, cwd=release, input=exact_json(inputs), capture_output=True, timeout=75)
    if result.returncode:
        detail = result.stderr.decode(errors="replace").strip().splitlines()[-1:]
        if detail and re.fullmatch(r"Q102_EXTERNAL_CLOSE_[A-Z_]+|ASTER_GLOBAL_RATE_BUDGET_[A-Z_]+(?::\d+)?", detail[0]):
            raise RuntimeError(detail[0])
        raise RuntimeError("Q102_APT_SIGNED_WITNESS_FAILED")
    require(0 < len(result.stdout) <= 2_000_000, "Q102_APT_WITNESS_SIZE")
    return json.loads(result.stdout)


def owned_state_digest(state):
    # Failed retries append only diagnostic records before this repair. Bind
    # every other field, and keep the exact diagnostic history in the successor.
    return digest(exact_json({key: value for key, value in state.items() if key != "failures"}))


def successor_state(before, witness, now):
    require(isinstance(witness, dict) and witness.keys() == {"proof", "next", "observedAt"},
            "Q102_APT_WITNESS_INVALID")
    close, observed = witness["proof"], witness["observedAt"]
    position = before.get("position") or {}
    require(before.get("runtimeCommitSha") == PLAN["q102SourceSha"] and before.get("strategyId") == SCOPE
            and before.get("version") == 1 and before.get("mode") == "LIVE"
            and position.get("symbol") == "APTUSDT" and position.get("side") == -1
            and not before.get("pending") and type(observed) is int and 0 <= now - observed <= 60_000,
            "Q102_APT_STATE_OR_WITNESS_CHANGED")
    require(isinstance(close, dict) and close.keys() ==
            {"symbol", "clientOrderId", "orderId", "fillId", "atMs", "quantity", "side", "price"}
            and close["symbol"] == position["symbol"] and close["quantity"] == position["quantity"] > 0
            and close["side"] == "BUY" and close["atMs"] == PLAN["ownerCloseAt"]
            and all(isinstance(close[key], str) and re.fullmatch(r"[1-9][0-9]{0,24}", close[key])
                    for key in ("orderId", "fillId"))
            and digest(json.dumps([close["fillId"], close["orderId"]], separators=(",", ":")).encode())
            == PLAN["ownerCloseFillSha256"], "Q102_APT_SIGNED_FILL_CHANGED")
    expected = {key: item for key, item in before.items() if key != "position"}
    expected.update(lastCompletedIdempotencyKey=PLAN["ownerCloseFillSha256"],
                    lastProcessedReferenceTs=max(before.get("lastProcessedReferenceTs") or 0, close["atMs"]),
                    lastReconciledAt=observed, updatedAt=observed)
    require(witness["next"] == expected, "Q102_APT_SUCCESSOR_OUTSIDE_APPROVED_FIELDS")
    return close, exact_json(expected)


def append_proof(previous, baseline_at, close, run_id):
    rows = previous.get("proofs", [])
    require(previous.get("schema") == "stable4-dd-owner-manual-close-set/v1"
            and [(row["runner"], row["symbol"]) for row in rows] == [("V4", "AAVEUSDT"), ("Q102", "FETUSDT")]
            and all(row["baselineAt"] == baseline_at for row in rows)
            and gate.RUN_ID_RE.fullmatch(run_id), "Q102_APT_PRIOR_CLOSE_PROOFS_CHANGED")
    return exact_json({**previous, "proofs": [*rows, {
        **close, "schema": "stable4-dd-owner-manual-close/v1", "runner": "Q102",
        "baselineAt": baseline_at, "reconciliationRunId": run_id,
    }]})


def verify_boundary(hold_snapshot):
    path = boot.INSTALL / "plan.json"
    require(digest(hold_snapshot()[0]) == PLAN["holdSha256"]
            and digest(root_bytes(path, 0o444)) == PLAN["bootPlanSha256"], "Q102_APT_HOLD_OR_BOOT_CHANGED")
    plan = boot.load_plan(path)
    pins = {row["scope"]: row["sha"] for row in plan["runners"]}
    require(pins[SCOPE] == PLAN["q102SourceSha"] and pins["V12_V4"] == PLAN["v4PreviousRuntimeSha"],
            "Q102_APT_RUNTIME_PIN_CHANGED")
    boot.verify_shared(plan)
    states = boot.inspect_units(plan, allow_q102_reconciliation=True)
    require(states["V12_V4"]["MainPID"] == "0" and states[SCOPE]["OrderPermitCurrent"]
            and not states["HYPE_TREND_LONG"]["OrderPermitCurrent"], "Q102_APT_RUNNER_BOUNDARY_CHANGED")
    require(digest(root_bytes(BASELINE, 0o440, gid=1000)) == PLAN["baselineSha256"]
            and digest(read_current_writer_unit()) == PLAN["priorUnitSha256"]
            and read_current_writer_unit() == pinned_unit(PLAN["writerRuntimeSha"]),
            "Q102_APT_ACCOUNTING_SOURCE_CHANGED")


def source_inputs():
    metadata, raw = read_known_file(Q102_STATE, 1000)
    require(metadata and metadata["uid"] == metadata["gid"] == 1000 and metadata["mode"] == 0o600
            and owned_state_digest(json.loads(raw)) == PLAN["q102OwnedStateSha256"], "Q102_APT_PRIOR_OWNERSHIP_CHANGED")
    proof_meta, proof = read_known_file(PROOF, 0)
    require(proof_meta and proof_meta["uid"] == proof_meta["gid"] == 0 and proof_meta["mode"] == 0o444
            and proof_meta["sha256"] == PLAN["priorProofSha256"], "Q102_APT_PRIOR_PROOF_CHANGED")
    return (metadata, raw), (proof_meta, proof)


def prepare(release, run_id, q102, proof):
    state = json.loads(q102[1])
    witness = signed_apt_witness(release, state)
    close, state_next = successor_state(state, witness, int(time.time() * 1000))
    baseline_at = json.loads(root_bytes(BASELINE, 0o440, gid=1000))["atMs"]
    return state_next, append_proof(json.loads(proof[1]), baseline_at, close, run_id)


def stop_writer():
    run("/usr/bin/systemctl", "stop", UNIT)
    require(run("/usr/bin/systemctl", "show", UNIT, "-p", "MainPID", "--value").strip() == "0",
            "Q102_APT_WRITER_NOT_QUIESCENT")


def apply_repair(release, hold_snapshot, run_id, reauthorize, lease):
    verify_boundary(hold_snapshot)
    q102, proof = source_inputs()
    state_next, proof_next = prepare(release, run_id, q102, proof)
    snapshot = RECOVERY / (run_id + "-q102-apt")
    manifest = None
    accounting = {}
    lease.assert_held()
    reauthorize()
    try:
        stop_writer()
        require(source_inputs() == (q102, proof), "Q102_APT_PRECOMMIT_CHANGED")
        manifest = capture_known_files(snapshot, SNAPSHOT_FILES, 1000)
        accounting = {path: read_accounting_file(path.name, with_metadata=True) for path in ACCOUNTING_FILES}
        for path, (_, raw) in accounting.items():
            gate.install_exact(snapshot / path.name, raw, mode=0o400)
        previous = json.loads(accounting[LEDGER][1])
        restore_one(PROOF, proof_next, proof[0])
        run("/usr/bin/systemctl", "start", UNIT)
        pid = writer_pid(PLAN["writerRuntimeSha"])
        restarts, marks = observe_writer(WINDOW_PLAN["accountingSourceSha"], pid)
        current = json.loads(read_accounting_file(LEDGER.name))
        validate_continuity(previous["state"], current["state"])
        require(current["liveEvidence"]["status"] == "RECONCILED"
                and current["liveEvidence"]["baselineAt"] == previous["liveEvidence"]["baselineAt"],
                "Q102_APT_DD_CONTINUITY_UNPROVEN")
        lease.assert_held()
        flat = gate._safe_flat_get(BASE / PLAN["v4PreviousRuntimeSha"])
        verify_boundary(hold_snapshot)
        reauthorize()
        lease.assert_held()
        require(read_known_file(Q102_STATE, 1000) == q102 and root_bytes(PROOF, 0o444) == proof_next
                and writer_pid(PLAN["writerRuntimeSha"]) == pid
                and 0 <= gate._now_ms() - flat["observedAt"] <= 60_000, "Q102_APT_COMMIT_BINDING_CHANGED")
        # Q102 rereads the file after acquiring this same shared lease. The stale
        # positioned state cannot enter its unlocked market-data writer branch.
        restore_one(Q102_STATE, state_next, q102[0])
        require(read_known_file(Q102_STATE, 1000)[1] == state_next, "Q102_APT_READBACK_FAILED")
    except BaseException:
        try:
            lease.assert_held()
            verify_boundary(hold_snapshot)
            stop_writer()
            if manifest is not None:
                require(read_known_file(Q102_STATE, 1000)[1] in (q102[1], state_next)
                        and root_bytes(PROOF, 0o444) in (proof[1], proof_next), "Q102_APT_ROLLBACK_CONFLICT")
                restore_known_files(snapshot, SNAPSHOT_FILES, manifest, fingerprints(SNAPSHOT_FILES, 1000), 1000)
                for path, (metadata, raw) in accounting.items():
                    current = read_accounting_file(path.name, with_metadata=True)
                    require(current[0] == metadata, "Q102_APT_ACCOUNTING_ROLLBACK_METADATA_CHANGED")
                    if current[1] != raw:
                        restore_one(path, raw, metadata)
                        require(read_accounting_file(path.name, with_metadata=True) == (metadata, raw),
                                "Q102_APT_ACCOUNTING_ROLLBACK_READBACK_FAILED")
            run("/usr/bin/systemctl", "start", UNIT)
            writer_pid(PLAN["writerRuntimeSha"])
        except BaseException as error:
            raise Q102DdRollbackUnsettled("Q102_APT_ROLLBACK_UNSETTLED") from error
        raise
    return {"status": "Q102_APT_DD_RECONCILED", "writerPid": pid, "nRestarts": restarts,
            "processingTimes": marks, "q102ServiceActions": 0, **ZERO}


def repair_apt_close(plan, hold_snapshot, run_id, *, preview, reauthorize):
    require(plan == PLAN and gate.RUN_ID_RE.fullmatch(run_id), "Q102_APT_EXACT_PLAN_REQUIRED")
    release = checked_release()
    # The existing DD release manifest also pins the deployed signed GET witness.
    sources = json.loads(root_bytes(release / "docs/production/STABLE4_DD30_INTEGRATED_SOURCE_MANIFEST_20261123.json",
                                   0o444, gid=1000))["sourceSha256"]
    for name in ("lib/disdex-quality102-external-close.ts",):
        require(digest(root_bytes(release / name, 0o444, gid=1000)) == sources[name],
                "Q102_APT_WITNESS_SOURCE_CHANGED")
    if preview:
        verify_boundary(hold_snapshot)
        q102, proof = source_inputs()
        _, prospective_proof = prepare(release, run_id, q102, proof)
        mark = capture_preview(release, manual_proof=prospective_proof)
        verify_boundary(hold_snapshot)
        require(source_inputs()[1] == proof, "Q102_APT_PREVIEW_PROOF_CHANGED")
        gate._safe_flat_get(BASE / PLAN["v4PreviousRuntimeSha"])
        return {"status": "Q102_APT_DD_PREFLIGHT_PASS", "targetQ102Sha": PLAN["q102SourceSha"],
                "reconciledPreviewAt": mark["atMs"], **ZERO}
    with repair_account_lease(run_id, source_sha=PLAN["v4PreviousRuntimeSha"]) as lease:
        return apply_repair(release, hold_snapshot, run_id, reauthorize, lease)

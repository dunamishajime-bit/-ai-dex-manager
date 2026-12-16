"""Replace only the read-only DD writer after a signed operator round trip."""
import json
from pathlib import Path
import subprocess

import disdex_runner_scoped_order_enable as gate
from disdex_aster_capacity_config_packet import sync_directory
from disdex_aster_capacity_recovery_files import (
    capture_known_files, fingerprints, read_known_file, restore_known_files, restore_one,
)
from disdex_stable4_dd_trade_window_repair import (
    ZERO, AccountingRollbackUnsettled, capture_preview, checked_release, pinned_unit,
    read_accounting_file, settled_account_lease, validate_continuity, writer_pid,
)
from disdex_stable4_dd_writer_repair import BASELINE, PROOF, RECOVERY, digest, root_bytes, save_previous_unit
from disdex_stable4_live_dd_prepare import BASE, STATE, UNIT, observe_writer, read_current_writer_unit, replace_writer_unit, require, run
from disdex_stable4_pinned_boot_restore import INSTALL, load_plan

OPERATOR_PROOF = Path("/etc/disdex/stable4-dd-operator-round-trips.json")
ROOT_FILES = (OPERATOR_PROOF,)
ACCOUNTING_FILES = (STATE / "dd-ledger.json", STATE / "private-book.json")
PLAN = json.loads(r'''
{
  "schema": "disdex-stable4-dd-operator-round-trip-repair/v1",
  "accountingSourceSha": "2609d22c25e20ea048eb6eca5be477c88597ff9c",
  "previousWriterRuntimeSha": "8f195ef10964df014049e0a5900fc410e1744b23",
  "writerRuntimeSha": "a2ecd9fe5a03b9447e419fecde6e362c4f9d078e",
  "v4RuntimeSha": "e827bea3f1865967e3871e321a4c3c6b4e60cf37",
  "manifestSha256": "4710eeb0ba7d8e6a5e8d35c459ee3325a81ee316cd1470dd99923a8fc1bec987",
  "baselineSha256": "b1946a0bc7b17c8376cc1a012d990a7b99608703c710d4b599374741d46b6b35",
  "priorUnitSha256": "3e15bc871d640ea714b09becfc99e2bb9ace9ee3a2dde07743bc4dad06744398",
  "priorProofSha256": "92399b2eb53312560cd5d65616784ce8eb6b5447db6378e4141be88c599e74b9",
  "bootPlanSha256": "8af7067ce04770acc14b1d4554aea18d97241e2a6f6670916f5b80e70c842221",
  "holdSha256": "928a1c83b08c6445211639631ed69ccf7ea935741cb21786c41fc63e294322cf",
  "symbol": "APTUSDT",
  "queryStartMs": 1797368400000,
  "queryEndMs": 1797379200000,
  "tradeCommitments": [
    {
      "orderSha256": "e414bca168a0d218b996058b65716f789340a794ebbac94be8535619b7041826",
      "fillSha256": "82c170a768d53031715fbd03e896b86b8f125da1020ccb6fca4da7cc75939274"
    },
    {
      "orderSha256": "1999d8f5f570b41aeeb6d5a4b44f0ed8b32e10365d567626ec5bd654116b012c",
      "fillSha256": "31b42cafa4ad0e586adbca726e193d7eca9324eb3a21d26abfc93a0cc6b49ec2"
    }
  ]
}
''')
SIGNED_WITNESS = r"""
const crypto = require("node:crypto");
const { AsterV3Client } = require("./lib/aster-v3-client.ts");
const input = JSON.parse(process.argv[1]);
const client = new AsterV3Client({
  baseUrl: process.env.ASTER_FUTURES_BASE_URL, userAddress: process.env.ASTER_USER_ADDRESS,
  privateKey: process.env.ASTER_API_PRIVATE_KEY, readOnlyRateLimitMaxRetries: 0,
  fetchImpl: (path, init) => {
    const url = new URL(path);
    if (init?.method !== "GET" || url.protocol !== "https:" || url.hostname !== "fapi.asterdex.com"
      || !["/fapi/v3/order", "/fapi/v3/userTrades"].includes(url.pathname)) throw Error("OPERATOR_WITNESS_GET_ONLY");
    return fetch(path, {...init, redirect: "error"});
  },
});
function hash(value) {
  const id = String(value);
  if (!/^\d+$/.test(id) || (typeof value === "number" && !Number.isSafeInteger(value)))
    throw Error("OPERATOR_WITNESS_ID_INVALID");
  return crypto.createHash("sha256").update(id).digest("hex");
}
async function main() {
  if (!client.hasTradingCredentials()) throw Error("OPERATOR_WITNESS_CREDENTIALS_MISSING");
  const fills = await client.getUserTrades(input.symbol, {
    startTime: input.queryStartMs, endTime: input.queryEndMs, limit: 1000,
  });
  const matched = [];
  for (const [index, commitment] of input.tradeCommitments.entries()) {
    const rows = fills.filter(row => row.symbol === input.symbol
      && hash(row.id) === commitment.fillSha256 && hash(row.orderId) === commitment.orderSha256);
    if (rows.length !== 1 || rows[0].positionSide !== "BOTH") throw Error("OPERATOR_WITNESS_FILL_NOT_UNIQUE");
    const row = rows[0];
    const order = await client.request({method:"GET", path:"/fapi/v3/order", signed:true,
      params:{symbol:input.symbol,orderId:String(row.orderId)},ratePriority:"RECONCILIATION"});
    if (order.symbol !== input.symbol || String(order.orderId) !== String(row.orderId) || order.status !== "FILLED"
      || order.side !== row.side || (order.reduceOnly === true) !== (index === 1)
      || Number(order.executedQty) !== Number(row.qty) || Number(order.avgPrice) !== Number(row.price))
      throw Error("OPERATOR_WITNESS_FILLED_ORDER_MISMATCH");
    matched.push({...commitment,side:row.side,atMs:row.time,quantity:Number(row.qty),price:Number(row.price)});
  }
  console.log(JSON.stringify({symbol:input.symbol,opening:matched[0],closing:matched[1]}));
}
main().catch(() => { console.error("OPERATOR_WITNESS_UNVERIFIED"); process.exitCode = 1; });
"""


def prove_round_trip(release, plan, run_id, baseline_at):
    shell = """
set -ae
. /etc/disdex/disdex-v13d-v11eq-v96.env
. /etc/disdex/disdex-v12-pengu-v2-v52.env
. /etc/disdex/disdex-v12-v4.env
set +a
export DISDEX_ASTER_GLOBAL_RATE_BUDGET_PATH=/var/lib/disdex/shared/aster-rate-budget.json
exec /usr/bin/node --import tsx -e "$1" "$2"
"""
    outcome = subprocess.run(
        ["/bin/bash", "-c", shell, "operator-witness", SIGNED_WITNESS, json.dumps(plan)],
        cwd=release, capture_output=True, text=True, timeout=50, check=False,
    )
    require(outcome.returncode == 0, "DD_OPERATOR_SIGNED_WITNESS_FAILED")
    row = json.loads(outcome.stdout)
    return build_proof(row, plan, run_id, baseline_at)


def build_proof(row, plan, run_id, baseline_at):
    require(set(row) == {"symbol", "opening", "closing"} and row["symbol"] == plan["symbol"]
            and gate.RUN_ID_RE.fullmatch(run_id), "DD_OPERATOR_WITNESS_CONTEXT_CHANGED")
    opened, closed = row["opening"], row["closing"]
    for fill, expected in zip((opened, closed), plan["tradeCommitments"], strict=True):
        require(set(fill) == {"orderSha256", "fillSha256", "side", "atMs", "quantity", "price"}
                and all(fill[k] == v for k, v in expected.items())
                and type(fill["atMs"]) is int and plan["queryStartMs"] <= fill["atMs"] <= plan["queryEndMs"]
                and type(fill["quantity"]) in (float, int) and fill["quantity"] > 0
                and type(fill["price"]) in (float, int) and fill["price"] > 0,
                "DD_OPERATOR_SIGNED_FILL_CHANGED")
    require(opened["side"] == "SELL" and closed["side"] == "BUY"
            and baseline_at < opened["atMs"] < closed["atMs"] and opened["quantity"] == closed["quantity"],
            "DD_OPERATOR_ROUND_TRIP_NOT_FLAT")
    return gate.canonical({"schema": "stable4-dd-operator-round-trips/v1", "baselineAt": baseline_at,
                           "reconciliationRunId": run_id, "trades": [row]})


def fixed_state(plan, hold_snapshot):
    checks = (
        (hold_snapshot()[0], "holdSha256"),
        (root_bytes(INSTALL / "plan.json", 0o444), "bootPlanSha256"),
        (root_bytes(BASELINE, 0o440, gid=1000), "baselineSha256"),
        (root_bytes(PROOF, 0o444), "priorProofSha256"),
    )
    for raw, key in checks:
        require(digest(raw) == plan[key], "DD_OPERATOR_FIXED_STATE_CHANGED:" + key)
    boot_plan = load_plan(INSTALL / "plan.json")
    require(any(row["scope"] == "V12_V4" and row["sha"] == plan["v4RuntimeSha"]
                for row in boot_plan["runners"]), "DD_OPERATOR_V4_PIN_CHANGED")
    gate._validate_shared_safety()


def quiesce_writer():
    run("/usr/bin/systemctl", "stop", UNIT)
    require(run("/usr/bin/systemctl", "show", UNIT, "--property=MainPID", "--value").strip() == "0",
            "DD_OPERATOR_WRITER_NOT_QUIESCENT")


def snapshot_accounting(archive):
    originals = {path: read_accounting_file(path.name, with_metadata=True) for path in ACCOUNTING_FILES}
    for path, (_, raw) in originals.items():
        gate.install_exact(archive / path.name, raw, mode=0o400)
    sync_directory(archive)
    return originals


def restore_accounting(archive, originals):
    current = {}
    for path, (metadata, raw) in originals.items():
        require(root_bytes(archive / path.name, 0o400) == raw, "DD_OPERATOR_ACCOUNTING_BACKUP_CHANGED")
        current[path] = read_accounting_file(path.name, with_metadata=True)
        require(current[path][0] == metadata, "DD_OPERATOR_ACCOUNTING_METADATA_CHANGED")
    for path, (metadata, raw) in originals.items():
        if current[path][1] != raw:
            restore_one(path, raw, metadata)
        require(read_accounting_file(path.name, with_metadata=True) == (metadata, raw),
                "DD_OPERATOR_ACCOUNTING_ROLLBACK_READBACK_FAILED")


def repair_operator_round_trip(plan, hold_snapshot, run_id, *, preview, reauthorize):
    require(plan == PLAN, "DD_OPERATOR_EXACT_PLAN_REQUIRED")
    release = checked_release(plan, additional_sources=(
        "lib/stable4-live-manual-roundtrip.ts", "lib/disdex-runner-cumulative-dd.ts",
    ))
    fixed_state(plan, hold_snapshot)
    before_unit = read_current_writer_unit()
    before_runtime = plan["previousWriterRuntimeSha"]
    require(before_unit == pinned_unit(before_runtime) and digest(before_unit) == plan["priorUnitSha256"]
            and read_known_file(OPERATOR_PROOF, 0) == (None, None), "DD_OPERATOR_PREDECESSOR_CHANGED")
    before_pid = writer_pid(before_runtime)
    baseline = json.loads(root_bytes(BASELINE, 0o440, gid=1000))
    require(baseline["releaseSha"] == plan["accountingSourceSha"], "DD_OPERATOR_BASELINE_SOURCE_CHANGED")
    diagnostic = BASE / plan["v4RuntimeSha"]

    def witness():
        fixed_state(plan, hold_snapshot)
        require(writer_pid(before_runtime) == before_pid and read_current_writer_unit() == before_unit
                and read_known_file(OPERATOR_PROOF, 0) == (None, None), "DD_OPERATOR_PREDECESSOR_CHANGED")
        return gate._safe_flat_get(diagnostic)

    def prepare():
        proof = prove_round_trip(release, plan, run_id, baseline["atMs"])
        report = capture_preview(release, operator_proof=proof)
        require(report.get("operatorFills") == 2, "DD_OPERATOR_SIGNED_PREVIEW_NOT_RECONCILED")
        return proof

    if preview:
        marks = [witness(), witness()]
        prepare()
        marks.append(witness())
        require(len({mark["observedAt"] for mark in marks}) == 3, "DD_OPERATOR_SIGNED_OBSERVATIONS_NOT_DISTINCT")
        return {"status": "DD_OPERATOR_ROUND_TRIP_PREFLIGHT_PASS", "writerRuntimeSha": release.name,
                "operatorFills": 2, "signedGets": 3, **ZERO}

    after_unit = pinned_unit(release.name)
    with settled_account_lease(run_id, source=plan["v4RuntimeSha"]) as lease:
        marks = [witness()]
        proof = prepare()
        marks.append(witness())
        lease.assert_held()
        reauthorize()
        save_previous_unit(before_unit, run_id)
        archive = RECOVERY / run_id / "accounting"
        snapshot = None
        accounting = None
        try:
            quiesce_writer()
            lease.assert_held()
            fixed_state(plan, hold_snapshot)
            require(read_known_file(OPERATOR_PROOF, 0) == (None, None), "DD_OPERATOR_PROOF_APPEARED")
            snapshot = capture_known_files(archive, ROOT_FILES, 0)
            accounting = snapshot_accounting(archive)
            before_state = json.loads(accounting[STATE / "dd-ledger.json"][1])["state"]
            restore_one(OPERATOR_PROOF, proof, {"uid": 0, "gid": 0, "mode": 0o444})
            require(root_bytes(OPERATOR_PROOF, 0o444) == proof, "DD_OPERATOR_PROOF_READBACK_FAILED")
            replace_writer_unit(before_unit, after_unit)
            run("/usr/bin/systemctl", "daemon-reload")
            run("/usr/bin/systemctl", "start", UNIT)
            pid = writer_pid(release.name)
            restarts, processing = observe_writer(plan["accountingSourceSha"], pid)
            state = json.loads(read_accounting_file("dd-ledger.json"))
            validate_continuity(before_state, state["state"])
            require(state["liveEvidence"].get("operatorFills") == 2, "DD_OPERATOR_LIVE_MARK_MISSING")
            marks.append(gate._safe_flat_get(diagnostic))
            require(len({mark["observedAt"] for mark in marks}) == 3, "DD_OPERATOR_SIGNED_OBSERVATIONS_NOT_DISTINCT")
            lease.assert_held()
            fixed_state(plan, hold_snapshot)
            require(read_current_writer_unit() == after_unit and writer_pid(release.name) == pid
                    and root_bytes(OPERATOR_PROOF, 0o444) == proof, "DD_OPERATOR_COMMIT_CHANGED")
            reauthorize()
        except BaseException:
            try:
                quiesce_writer()
                fixed_state(plan, hold_snapshot)
                gate._safe_flat_get(diagnostic)
                installed = read_current_writer_unit()
                require(installed in (before_unit, after_unit), "DD_OPERATOR_ROLLBACK_UNIT_CHANGED")
                if snapshot is not None:
                    require(read_known_file(OPERATOR_PROOF, 0)[1] in (None, proof), "DD_OPERATOR_ROLLBACK_PROOF_CHANGED")
                    restore_known_files(archive, ROOT_FILES, snapshot, fingerprints(ROOT_FILES, 0), 0)
                if accounting is not None:
                    restore_accounting(archive, accounting)
                if installed == after_unit:
                    replace_writer_unit(after_unit, before_unit)
                run("/usr/bin/systemctl", "daemon-reload")
                run("/usr/bin/systemctl", "start", UNIT)
                writer_pid(before_runtime)
            except BaseException as error:
                raise AccountingRollbackUnsettled("DD_OPERATOR_ROLLBACK_UNSETTLED") from error
            raise

    return {"status": "DD_OPERATOR_ROUND_TRIP_RECONCILED", "writerRuntimeSha": release.name,
            "writerPid": pid, "nRestarts": restarts, "processingTimes": processing,
            "operatorFills": 2, "signedGets": 3, "holdSha256": plan["holdSha256"], **ZERO}

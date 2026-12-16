#!/usr/bin/env python3
"""Repair signed trade-history collection for the existing DD accounting writer."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import stat
import subprocess
from tempfile import TemporaryDirectory

from disdex_aster_capacity_account_lease import SHARED_LOCK, account_lease
from disdex_aster_capacity_config_packet import sync_directory
from disdex_aster_capacity_recovery_files import read_known_file
import disdex_runner_scoped_order_enable as gate
from disdex_stable4_dd_writer_repair import BASELINE, PROOF, RECOVERY, digest, root_bytes, save_previous_unit
from disdex_stable4_live_dd_prepare import (
    BASE, STATE, UNIT, bind_live_dd_source, observe_writer, read_current_writer_unit,
    replace_writer_unit, require, run, writer_unit,
)
from disdex_stable4_pinned_boot_restore import INSTALL


PLAN = {
    "schema": "disdex-stable4-dd-trade-window-repair/v1",
    "accountingSourceSha": "2609d22c25e20ea048eb6eca5be477c88597ff9c",
    "priorWriterRuntimeSha": "4730c8157854e240e4102e94c60e0e03fcb52132",
    "writerRuntimeSha": "8f195ef10964df014049e0a5900fc410e1744b23",
    "manifestSha256": "61650cd488fa5aebf4110e3a4640b769297fa5ee417b0210359b3a2ee717a048",
    "baselineSha256": "b1946a0bc7b17c8376cc1a012d990a7b99608703c710d4b599374741d46b6b35",
    "priorUnitSha256": "135e3e91d3540c6e500e312df07f953afde2b52b9898d9521464d31919cc639f",
    "priorProofSha256": "700a44bdba7f0a9cc5d058377e4a22435ebaa231589ca00f5c1ce3869387224c",
    "holdSha256": "928a1c83b08c6445211639631ed69ccf7ea935741cb21786c41fc63e294322cf",
    "bootPlanSha256": "7bb09a1678bdf51e714801e317b84dbb96693197257f40c80595140fcc8b1b39",
    "v4PreviousRuntimeSha": "8d871a78f3c1632678d833653d3d91b9283b8ce2",
    "v4BindingRuntimeSha": "e827bea3f1865967e3871e321a4c3c6b4e60cf37",
    "changesOrderAuthority": False,
    "resetsAccounting": False
}
ORPHAN_PLAN = {
    "schema": "disdex-stable4-dd-trade-window-expired-lease/v1",
    "repairRunId": "49544759058",
    "lockSha256": "3d7af68197ba803b2e99c008d8c3e6a9c271af2effef0ed8b89a9479d4d28459",
    "v4BindingRuntimeSha": "e827bea3f1865967e3871e321a4c3c6b4e60cf37",
    "writerRuntimeSha": "8f195ef10964df014049e0a5900fc410e1744b23",
    "holdSha256": "928a1c83b08c6445211639631ed69ccf7ea935741cb21786c41fc63e294322cf",
    "changesOrderAuthority": False,
    "resetsAccounting": False
}
WRITER = "scripts/disdex-stable4-live-dd-writer.ts"
MANIFEST = "docs/production/STABLE4_DD30_INTEGRATED_SOURCE_MANIFEST_20261123.json"
ZERO = {"ordersEnabled": False, "ordersSent": 0, "cancelsSent": 0, "positionChangesSent": 0}
PREVIEW = r"""
const fs = require("node:fs");
const { AsterV3Client } = require("./lib/aster-v3-client.ts");
const { readStable4ManualCloseProofs } = require("./lib/stable4-live-manual-close.ts");
const { Stable4LiveDdWriter } = require("./lib/stable4-live-dd-writer.ts");
async function main() {
  const baseline = JSON.parse(fs.readFileSync("/etc/disdex/stable4-live-dd-baseline.json", "utf8"));
  const proofs = await readStable4ManualCloseProofs("/etc/disdex/stable4-dd-owner-manual-close.json", baseline);
  const client = new AsterV3Client({
    userAddress: process.env.ASTER_USER_ADDRESS, privateKey: process.env.ASTER_API_PRIVATE_KEY,
    baseUrl: process.env.ASTER_FUTURES_BASE_URL, readOnlyRateLimitMaxRetries: 0,
    fetchImpl: (path, init) => {
      const url = new URL(path);
      if (init?.method !== "GET" || url.protocol !== "https:" || url.hostname !== "fapi.asterdex.com"
          || !["balance", "positionRisk", "order", "userTrades", "income"]
            .some(name => url.pathname === "/fapi/v3/" + name)) throw Error("DD_PREVIEW_GET_ONLY");
      return fetch(path, {...init, redirect: "error"});
    },
  });
  if (!client.hasTradingCredentials()) throw Error("DD_PREVIEW_SIGNED_ACCESS_REQUIRED");
  const directory = process.argv[1];
  const worker = new Stable4LiveDdWriter(directory, baseline, client, proofs);
  const mark = await worker.step();
  const book = JSON.parse(fs.readFileSync(worker.bookPath, "utf8"));
  const owners = new Map(Object.values(book.orders).map(o => [o.symbol + "|" + o.orderId, o]));
  const roundtrip = [1797267745650, 1797314499450].map(time => Object.values(book.fills).find(
    trade => trade.symbol === "RENDERUSDT" && trade.time === time,
  ));
  if (!roundtrip.every((trade, index) => {
    if (!trade) return false;
    const order = owners.get(trade.symbol + "|" + trade.orderId);
    const income = Object.values(book.income).filter(row => row.symbol === trade.symbol && row.asset === "USDT"
      && String(row.tradeId) === String(trade.id));
    return order?.runner === "Q102" && order.reduceOnly === (index === 1)
      && trade.side === (index === 0 ? "SELL" : "BUY")
      && income.some(row => row.incomeType === "COMMISSION")
      && (index === 0 || income.some(row => row.incomeType === "REALIZED_PNL"));
  }) || Number(roundtrip[0].qty) <= 0 || Number(roundtrip[0].qty) !== Number(roundtrip[1].qty)) {
    throw Error("DD_PREVIEW_RENDER_ROUNDTRIP_NOT_RECONCILED");
  }
  console.log(JSON.stringify({...mark, q102RecoveredTrades: roundtrip.length, mutationCount: 0}));
}
main().catch(error => {
  const reason = error instanceof Error ? error.message : "";
  console.error(/^(?:STABLE4_LIVE_[A-Z0-9_]+|DD_PREVIEW_[A-Z0-9_]+|ASTER_GLOBAL_RATE_BUDGET_[A-Z0-9_]+(?::\d{1,9})?)$/.test(reason)
    ? reason : "DD_PREVIEW_SIGNED_READ_FAILED");
  process.exitCode = 1;
});
"""


def read_accounting_file(name, *, with_metadata=False):
    path = STATE / name
    require(path.resolve() == path, "DD_WINDOW_BOOK_PATH_UNTRUSTED")
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as file:
        info = os.fstat(file.fileno())
        require(stat.S_ISREG(info.st_mode) and info.st_uid == 1000 and info.st_gid == 1000
                and not info.st_mode & 0o007 and 0 < info.st_size < 8_000_000, "DD_WINDOW_BOOK_UNTRUSTED")
        raw = file.read(8_000_000)
        require(len(raw) == info.st_size, "DD_WINDOW_BOOK_CHANGED")
        if with_metadata:
            return {"uid": info.st_uid, "gid": info.st_gid, "mode": stat.S_IMODE(info.st_mode)}, raw
        return raw


def checked_release(plan=PLAN, *, additional_sources=()):
    source = plan["writerRuntimeSha"]
    release = BASE / source
    require(release.resolve() == release
            and root_bytes(release / ".disdex-release-sha", 0o444, gid=1000).decode().strip() == source,
            "DD_WINDOW_WRITER_NOT_STAGED")
    raw = root_bytes(release / MANIFEST, 0o444, gid=1000)
    require(digest(raw) == plan["manifestSha256"], "DD_WINDOW_MANIFEST_CHANGED")
    sources = json.loads(raw)["sourceSha256"]
    for name in (WRITER, "lib/aster-v3-client.ts", "lib/stable4-live-accounting.ts",
                 "lib/stable4-live-dd-baseline.ts", "lib/stable4-live-dd-writer.ts",
                 "lib/stable4-live-manual-close.ts", "lib/stable4-cumulative-dd-ledger.ts", *additional_sources):
        require(digest(root_bytes(release / name, 0o444, gid=1000)) == sources[name],
                "DD_WINDOW_WRITER_SOURCE_MISMATCH:" + name)
    return release


def pinned_unit(runtime):
    accounting = PLAN["accountingSourceSha"]
    original = writer_unit(accounting).encode()
    require(original.count(WRITER.encode()) == 1, "DD_WINDOW_WRITER_TEMPLATE_CHANGED")
    return original.replace(WRITER.encode(), str(BASE / runtime / WRITER).encode()).replace(
        f"DISDEX_RUNTIME_COMMIT_SHA={accounting}".encode(), f"DISDEX_RUNTIME_COMMIT_SHA={runtime}".encode(),
    )


def verify_fixed_files(hold_snapshot):
    checks = (
        (hold_snapshot()[0], "holdSha256"),
        (root_bytes(INSTALL / "plan.json", 0o444), "bootPlanSha256"),
        (root_bytes(BASELINE, 0o440, gid=1000), "baselineSha256"),
        (root_bytes(PROOF, 0o444), "priorProofSha256"),
    )
    for content, key in checks:
        require(digest(content) == PLAN[key], "DD_WINDOW_FIXED_STATE_CHANGED:" + key)


def writer_pid(runtime):
    pid = int(run("/usr/bin/systemctl", "show", UNIT, "--property=MainPID", "--value").strip())
    require(pid > 0 and run("/usr/bin/systemctl", "is-active", UNIT).strip() == "active"
            and run("/usr/bin/systemctl", "is-enabled", UNIT).strip() == "enabled"
            and not run("/usr/bin/systemctl", "show", UNIT, "--property=DropInPaths", "--value").strip()
            and (Path("/proc") / str(pid) / "cwd").resolve() == BASE / PLAN["accountingSourceSha"],
            "DD_WINDOW_WRITER_UNIT_STATE_CHANGED")
    args = (Path("/proc") / str(pid) / "cmdline").read_bytes().split(b"\0")
    require(str(BASE / runtime / WRITER).encode() in args, "DD_WINDOW_WRITER_RUNTIME_MISMATCH")
    return pid


def capture_preview(release, *, manual_proof=None, operator_proof=None, external_reconcile=False):
    shell = """
set -ae
. /etc/disdex/disdex-v13d-v11eq-v96.env
. /etc/disdex/disdex-v12-pengu-v2-v52.env
. /etc/disdex/disdex-v12-v4.env
set +a
export DISDEX_ASTER_GLOBAL_RATE_BUDGET_PATH=/var/lib/disdex/shared/aster-rate-budget.json
exec /usr/bin/node --import tsx -e "$1" "$2"
"""
    with TemporaryDirectory(prefix="disdex-dd-trade-window-preview-") as directory:
        for name in ("intents.jsonl", "private-book.json", "dd-ledger.json"):
            path = Path(directory) / name
            path.write_bytes(read_accounting_file(name))
            path.chmod(0o600)
        program = PREVIEW
        if manual_proof is not None:
            proof_path = Path(directory) / "manual-close.json"
            proof_path.write_bytes(manual_proof)
            proof_path.chmod(0o444)
            program = PREVIEW.replace('"/etc/disdex/stable4-dd-owner-manual-close.json"',
                                      'process.argv[1] + "/manual-close.json"')
        if operator_proof is not None:
            proof_path = Path(directory) / "operator-round-trips.json"
            proof_path.write_bytes(operator_proof)
            proof_path.chmod(0o444)
            original = "const worker = new Stable4LiveDdWriter(directory, baseline, client, proofs);"
            replacement = '''const { readStable4OperatorRoundTrips } = require("./lib/stable4-live-manual-roundtrip.ts");
  const trades = await readStable4OperatorRoundTrips(directory + "/operator-round-trips.json", baseline);
  const worker = new Stable4LiveDdWriter(directory, baseline, client, proofs, trades);'''
            require(program.count(original) == 1, "DD_OPERATOR_PREVIEW_PROGRAM_CHANGED")
            program = program.replace(original, replacement)
        if external_reconcile:
            require(operator_proof is not None, "DD_EXTERNAL_PREVIEW_PROOF_REQUIRED")
            program = program.replace('"order", "userTrades", "income"', '"order", "userTrades", "income", "openOrders"')
            program = program.replace('url.hostname !== "fapi.asterdex.com"',
                                      'url.hostname !== "fapi.asterdex.com" || !url.searchParams.has("signature")')
            original = "const worker = new Stable4LiveDdWriter(directory, baseline, client, proofs, trades);"
            require(program.count(original) == 1, "DD_EXTERNAL_PREVIEW_PROGRAM_CHANGED")
            program = program.replace(original,
                                      "const worker = new Stable4LiveDdWriter(directory, baseline, client, proofs, trades, true);")
            original = "  console.log(JSON.stringify({...mark, q102RecoveredTrades: roundtrip.length, mutationCount: 0}));"
            require(program.count(original) == 1, "DD_EXTERNAL_PREVIEW_WITNESS_CHANGED")
            program = program.replace(original, r'''
  const { createHash } = require("node:crypto");
  const { exactVenueId } = require("./lib/stable4-live-accounting.ts");
  const { attestStable4ExternalOrder } = require("./lib/stable4-live-external-order.ts");
  const hash = value => createHash("sha256").update(exactVenueId(value)).digest("hex");
  let historicalExternalOrdersVerified = 0;
  for (const trip of trades) {
    for (const expected of [trip.opening, trip.closing]) {
      const matches = Object.values(book.fills).filter(f => f.symbol === trip.symbol && hash(f.orderId) === expected.orderSha256);
      if (matches.length !== 1 || hash(matches[0].id) !== expected.fillSha256)
        throw Error("DD_PREVIEW_EXTERNAL_SIGNED_FILL_UNVERIFIED");
      const id = exactVenueId(matches[0].orderId), order = await client.getOrderByVenueId(trip.symbol, id);
      const proof = attestStable4ExternalOrder(order, trip.symbol, id, matches, baseline.atMs, Date.now());
      if (proof.side !== expected.side || proof.reduceOnly !== (expected === trip.closing))
        throw Error("DD_PREVIEW_EXTERNAL_SIGNED_ORDER_UNVERIFIED");
      historicalExternalOrdersVerified++;
    }
  }
  if (book.externalReconciliation?.since !== mark.atMs || historicalExternalOrdersVerified !== 2)
    throw Error("DD_PREVIEW_EXTERNAL_CHECKPOINT_UNVERIFIED");
  console.log(JSON.stringify({...mark, q102RecoveredTrades: roundtrip.length, historicalExternalOrdersVerified, mutationCount: 0}));
''')
        result = subprocess.run(
            ["/bin/bash", "-c", shell, "dd-window-preview", program, directory],
            cwd=release, capture_output=True, text=True, timeout=55, check=False,
        )
        if result.returncode != 0:
            last = result.stderr.strip().splitlines()[-1:]
            detail = last[0] if last and len(last[0]) < 140 and all(
                c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ_0123456789:" for c in last[0]
            ) else "CHECK_FAILED"
            raise RuntimeError("DD_WINDOW_SIGNED_PREVIEW:" + detail)
        preview = json.loads(result.stdout.strip().splitlines()[-1])
        require(preview.get("status") == "RECONCILED" and preview.get("mutationCount") == 0
                and preview.get("openPositions") == 0 and preview.get("q102RecoveredTrades") == 2,
                "DD_WINDOW_PREVIEW_UNVERIFIED")
        return preview


def validate_continuity(previous, current):
    require(current["releaseSha"] == previous["releaseSha"] == PLAN["accountingSourceSha"]
            and current["updatedAt"] > previous["updatedAt"]
            and set(current["runners"]) == set(previous["runners"])
            and all(current["runners"][runner]["maximumDd"] >= prior["maximumDd"]
                    for runner, prior in previous["runners"].items()), "DD_WINDOW_CUMULATIVE_HISTORY_CHANGED")


class AccountingRollbackUnsettled(RuntimeError):
    """An unverified rollback preserves the lock for signed reconciliation."""


@contextmanager
def settled_account_lease(run_id, *, source=None):
    with account_lease(source or PLAN["v4PreviousRuntimeSha"], run_id) as lease:
        try:
            yield lease
        except AccountingRollbackUnsettled:
            raise
        except BaseException:
            lease.release()
            raise
        else:
            lease.release()


def repair_trade_windows(plan, hold_snapshot, run_id, goal_id, *, preview, reauthorize):
    require(plan == PLAN, "DD_WINDOW_EXACT_PLAN_REQUIRED")
    release = checked_release()
    before = read_current_writer_unit()
    prior_runtime = PLAN["priorWriterRuntimeSha"]
    require(before == pinned_unit(prior_runtime) and digest(before) == PLAN["priorUnitSha256"],
            "DD_WINDOW_PRIOR_WRITER_CHANGED")
    verify_fixed_files(hold_snapshot)
    prior_pid = writer_pid(prior_runtime)
    diagnostic = BASE / PLAN["v4PreviousRuntimeSha"]

    def witness():
        verify_fixed_files(hold_snapshot)
        gate._validate_shared_safety()
        require(writer_pid(prior_runtime) == prior_pid and read_current_writer_unit() == before,
                "DD_WINDOW_PRIOR_WRITER_CHANGED")
        return gate._safe_flat_get(diagnostic)

    if preview:
        marks = [witness(), witness()]
        report = capture_preview(release)
        marks.append(witness())
        require(len({mark["observedAt"] for mark in marks}) == 3, "DD_WINDOW_VENUE_READS_NOT_DISTINCT")
        return {"status": "DD_TRADE_WINDOW_PREFLIGHT_PASS", "writerRuntimeSha": release.name,
                "q102RecoveredTrades": report["q102RecoveredTrades"], "signedGets": len(marks), **ZERO}

    after = pinned_unit(release.name)
    with settled_account_lease(run_id) as lease:
        marks = [witness()]
        previous = json.loads(read_accounting_file("dd-ledger.json"))["state"]
        report = capture_preview(release)
        marks.append(witness())
        lease.assert_held()
        reauthorize()
        save_previous_unit(before, run_id)
        try:
            run("/usr/bin/systemctl", "stop", UNIT)
            require(run("/usr/bin/systemctl", "show", UNIT, "--property=MainPID", "--value").strip() == "0",
                    "DD_WINDOW_PRIOR_WRITER_NOT_QUIESCENT")
            lease.assert_held()
            verify_fixed_files(hold_snapshot)
            replace_writer_unit(before, after)
            run("/usr/bin/systemctl", "daemon-reload")
            run("/usr/bin/systemctl", "start", UNIT)
            pid = writer_pid(release.name)
            restarts, processing = observe_writer(PLAN["accountingSourceSha"], pid)
            state = json.loads(read_accounting_file("dd-ledger.json"))
            validate_continuity(previous, state["state"])
            marks.append(gate._safe_flat_get(diagnostic))
            require(len({mark["observedAt"] for mark in marks}) == 3, "DD_WINDOW_VENUE_READS_NOT_DISTINCT")
            lease.assert_held()
            verify_fixed_files(hold_snapshot)
            gate._validate_shared_safety()
            require(read_current_writer_unit() == after and writer_pid(release.name) == pid,
                    "DD_WINDOW_NEW_WRITER_CHANGED")
            reauthorize()
            binding = bind_live_dd_source(PLAN["v4BindingRuntimeSha"], "V4", goal_id)
        except BaseException:
            try:
                run("/usr/bin/systemctl", "stop", UNIT)
                installed = read_current_writer_unit()
                require(installed in (before, after), "DD_WINDOW_ROLLBACK_UNIT_CHANGED")
                if installed == after:
                    replace_writer_unit(after, before)
                run("/usr/bin/systemctl", "daemon-reload")
                run("/usr/bin/systemctl", "start", UNIT)
                writer_pid(prior_runtime)
            except BaseException as rollback_error:
                raise AccountingRollbackUnsettled("DD_WINDOW_ROLLBACK_UNSETTLED") from rollback_error
            raise
    return {"status": "DD_TRADE_WINDOW_RECOVERY_COMMITTED", "writerRuntimeSha": release.name,
            "baselineAt": state["liveEvidence"]["baselineAt"], "processingTimes": processing,
            "writerPid": pid, "nRestarts": restarts, "holdSha256": PLAN["holdSha256"],
            "q102RecoveredTrades": report["q102RecoveredTrades"], "signedGets": len(marks),
            "v4BindingStatus": binding["status"], "v4BindingRuntimeSha": PLAN["v4BindingRuntimeSha"], **ZERO}


def validate_expired_trade_window_lease(value, now):
    require(isinstance(value, dict) and value.get("schema") == "disdex-account-lock/v1"
            and value.get("accountScope") == "ASTER_FUTURES"
            and value.get("ownerId") == "STABLE4_ASTER_CAPACITY:" + ORPHAN_PLAN["repairRunId"]
            and value.get("reservations") == [] and type(value.get("expiresAt")) is int
            and 0 < value["expiresAt"] < now, "DD_WINDOW_ORPHAN_LEASE_INELIGIBLE")


def require_origin_coordinator_absent():
    run_id = ORPHAN_PLAN["repairRunId"].encode("ascii")
    for process in Path("/proc").glob("[0-9]*/cmdline"):
        try:
            args = process.read_bytes().split(b"\0")
        except (FileNotFoundError, ProcessLookupError):
            continue
        require(not (run_id in args and any(b"STABLE4_ASTER_CAPACITY:" in arg for arg in args)),
                "DD_WINDOW_ORPHAN_COORDINATOR_RUNNING")


def archive_expired_trade_window_lease(plan, hold_snapshot, run_id, *, preview, reauthorize):
    require(plan == ORPHAN_PLAN and re.fullmatch(r"[0-9]{1,20}", run_id), "DD_WINDOW_ORPHAN_PLAN_REQUIRED")
    archive = RECOVERY / ORPHAN_PLAN["repairRunId"]
    gate.trusted_dir(archive, 0o700)
    require(digest(root_bytes(archive / "writer.service", 0o400)) == PLAN["priorUnitSha256"],
            "DD_WINDOW_ORPHAN_WRITER_ROLLBACK_EVIDENCE_INVALID")
    metadata, original = read_known_file(SHARED_LOCK, 1000)
    require(metadata == {"uid": 1000, "gid": 1000, "mode": 0o600, "sha256": ORPHAN_PLAN["lockSha256"]},
            "DD_WINDOW_ORPHAN_LOCK_CHANGED")
    validate_expired_trade_window_lease(json.loads(original), gate._now_ms())
    require_origin_coordinator_absent()

    def witness():
        verify_fixed_files(hold_snapshot)
        require(read_current_writer_unit() == pinned_unit(PLAN["writerRuntimeSha"]),
                "DD_WINDOW_ORPHAN_COMMITTED_WRITER_CHANGED")
        writer_pid(PLAN["writerRuntimeSha"])
        gate._validate_live_dd_observer(PLAN["v4BindingRuntimeSha"], "V4")
        gate._validate_shared_safety()
        require(read_known_file(SHARED_LOCK, 1000) == (metadata, original), "DD_WINDOW_ORPHAN_LOCK_CHANGED")

    pending = SHARED_LOCK.with_name("pending-exposure.json")
    pending_before = read_known_file(pending, 1000)
    witness()
    diagnostic = BASE / PLAN["v4PreviousRuntimeSha"]
    marks = [gate._safe_flat_get(diagnostic) for _ in range(3)]
    witness()
    require(len({mark["observedAt"] for mark in marks}) == 3 and read_known_file(pending, 1000) == pending_before,
            "DD_WINDOW_ORPHAN_RECONCILIATION_CHANGED")
    require_origin_coordinator_absent()
    if not preview:
        reauthorize()
        destination = archive / f"expired-account-lease-{run_id}.json"
        require(not destination.exists() and not destination.is_symlink()
                and read_known_file(SHARED_LOCK, 1000) == (metadata, original),
                "DD_WINDOW_ORPHAN_ARCHIVE_CONFLICT")
        os.rename(SHARED_LOCK, destination)
        os.chown(destination, 0, 0)
        sync_directory(archive)
        sync_directory(SHARED_LOCK.parent)
        require(root_bytes(destination, 0o600) == original, "DD_WINDOW_ORPHAN_ARCHIVE_READBACK")
    status = "DD_TRADE_WINDOW_ORPHAN_PREFLIGHT_PASS" if preview else "DD_TRADE_WINDOW_ORPHAN_ARCHIVED"
    return {"status": status, "repairRunId": ORPHAN_PLAN["repairRunId"], "signedGets": len(marks),
            "holdSha256": PLAN["holdSha256"], "writerRuntimeSha": PLAN["writerRuntimeSha"], **ZERO}

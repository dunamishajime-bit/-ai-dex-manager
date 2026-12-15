"""Protected reconciliation of the one signed FET close against Q102 and shared DD."""

from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import subprocess
import time

from disdex_aster_capacity_account_lease import account_lease, SHARED_LOCK
from disdex_aster_capacity_config_packet import sync_directory
from disdex_aster_capacity_recovery_files import read_known_file, restore_one
from disdex_stable4_dd_writer_repair import (
    ACCOUNTING_SOURCE, BASELINE, BASELINE_HASH, PROOF, RECOVERY, digest, read_current_writer_unit,
    root_bytes, save_previous_unit,
)
from disdex_stable4_live_dd_prepare import BASE, STATE as DD_STATE, UNIT as DD_UNIT
from disdex_stable4_live_dd_prepare import observe_writer, replace_writer_unit, require, run, writer_unit
import disdex_runner_scoped_order_enable as gate


Q102_SOURCE = "349be116c47c52291d01c77ad0eeaa9e97aa6558"
V4_SOURCE = "c46ce929d783651357a63d60422bde49a42926a9"
WRITER_SOURCE = "4730c8157854e240e4102e94c60e0e03fcb52132"
Q102_STATE = Path("/var/lib/disdex/quality102-causal-v1/state.json")
Q102_STATE_HASH = "a3270ad2d86a0efeff819b98ab3160750d0520c88e60ca121f3132fdb45517d5"
OLD_PROOF_HASH = "c6b5b77727a342b02d1ed93efc572f18711e3fab58ff42ce9b613e005836ccd7"
OLD_WRITER_HASH = "1ac9307c114831a40b0186e107b4dc15a4fa2ec913888356975ef10f48829f06"
BOOT_HASH = "2f2b631d34dc73cfe92d9f77d32f1fcc523fd3f325b7aee397469cce7f5c5690"
HOLD_HASH = "928a1c83b08c6445211639631ed69ccf7ea935741cb21786c41fc63e294322cf"
MANIFEST_HASH = "dc6593f4915611bd2db3d635715dea8eacac0ff8a1f2b73095b48bbd03ba66a4"
FILL_HASH = "21f972e00bc9724d46b519f4b7688a722afa5eca6732a8950d5570f2c307aa60"
FILL_AT = 1796956873950
COMMITTED_RUN = "48911238861"
COMMITTED_PROOF = "700a44bdba7f0a9cc5d058377e4a22435ebaa231589ca00f5c1ce3869387224c"
EXPIRED_LEASE = "a7f140c98f239fc0bba4703c461777ce5738c0310a967c66cca00448b3aa6b91"
PENDING = Path("/var/lib/disdex/shared/pending-exposure.json")
WITNESS = "scripts/disdex-quality102-external-close-witness.ts"
WRITER = "scripts/disdex-stable4-live-dd-writer.ts"
PLAN = {
    "schema": "disdex-q102-dd-external-close-repair/v1",
    "accountingSourceSha": ACCOUNTING_SOURCE, "writerRuntimeSha": WRITER_SOURCE,
    "q102SourceSha": Q102_SOURCE, "q102StateSha256": Q102_STATE_HASH,
    "baselineSha256": BASELINE_HASH, "priorUnitSha256": OLD_WRITER_HASH,
    "priorProofSha256": OLD_PROOF_HASH, "ownerCloseFillSha256": FILL_HASH,
    "holdSha256": HOLD_HASH, "bootPlanSha256": BOOT_HASH,
    "changesOrderAuthority": False, "resetsAccounting": False, "restartExistingQ102": True,
}
ORPHAN_PLAN = {
    "schema": "disdex-q102-dd-expired-repair-lease/v1", "repairRunId": COMMITTED_RUN,
    "lockSha256": EXPIRED_LEASE, "holdSha256": HOLD_HASH,
    "ordersEnabled": False, "changesOrderAuthority": False,
}


class Q102DdRollbackUnsettled(RuntimeError):
    """Keep the lease if any part of an attempted rollback cannot be verified."""


@contextmanager
def repair_account_lease(run_id, *, source_sha=V4_SOURCE):
    with account_lease(source_sha, run_id) as lease:
        try:
            yield lease
        except Q102DdRollbackUnsettled:
            raise
        except BaseException:
            lease.release()
            raise
        else:
            lease.release()


def exact_json(value):
    return (json.dumps(value, ensure_ascii=True, separators=(",", ":"), sort_keys=True) + "\n").encode("ascii")


def validate_witness(before, witness, now):
    require(isinstance(witness, dict) and set(witness) == {"proof", "next", "observedAt"},
            "Q102_DD_WITNESS_SHAPE")
    proof, after, observed = witness["proof"], witness["next"], witness["observedAt"]
    require(type(observed) is int and 0 <= now - observed <= 60_000, "Q102_DD_WITNESS_STALE")
    require(isinstance(proof, dict) and set(proof) ==
            {"symbol", "clientOrderId", "orderId", "fillId", "atMs", "quantity", "side", "price"}
            and proof["symbol"] == "FETUSDT" and proof["side"] == "BUY" and proof["quantity"] == 776
            and proof["atMs"] == FILL_AT and proof["price"] == 0.0883
            and re.fullmatch(r"[A-Za-z0-9_.:/-]{1,128}", proof["clientOrderId"] or "")
            and all(isinstance(proof[k], str) and re.fullmatch(r"[1-9][0-9]{0,24}", proof[k]) for k in ("orderId", "fillId"))
            and digest(json.dumps([proof["fillId"], proof["orderId"]], separators=(",", ":")).encode()) == FILL_HASH,
            "Q102_DD_APPROVED_FILL_CHANGED")
    position = before.get("position") or {}
    require(before.get("runtimeCommitSha") == Q102_SOURCE and before.get("strategyId") == "QUALITY102_CAUSAL_V1"
            and before.get("mode") == "LIVE" and before.get("version") == 1 and not before.get("pending")
            and position.get("symbol") == proof["symbol"] and position.get("side") == -1
            and position.get("quantity") == proof["quantity"], "Q102_DD_PRIOR_OWNERSHIP_CHANGED")
    expected = {key: item for key, item in before.items() if key != "position"}
    expected.update(lastCompletedIdempotencyKey=FILL_HASH,
                    lastProcessedReferenceTs=max(before.get("lastProcessedReferenceTs") or 0, FILL_AT),
                    lastReconciledAt=observed, updatedAt=observed)
    require(after == expected, "Q102_DD_SUCCESSOR_OUTSIDE_APPROVED_FIELDS")
    return proof, exact_json(after)


def append_proof(previous, baseline_at, proof, run_id):
    require(previous.get("schema") == "stable4-dd-owner-manual-close/v1" and previous.get("baselineAt") == baseline_at
            and previous.get("runner") == "V4" and previous.get("symbol") == "AAVEUSDT"
            and re.fullmatch(r"[0-9]{1,20}", run_id), "Q102_DD_PREVIOUS_PROOF_CHANGED")
    return {"schema": "stable4-dd-owner-manual-close-set/v1", "proofs": [
        previous, {**proof, "schema": "stable4-dd-owner-manual-close/v1", "runner": "Q102",
                   "baselineAt": baseline_at, "reconciliationRunId": run_id},
    ]}


def inspect_unchanged(hold_snapshot):
    import disdex_stable4_pinned_boot_restore as boot

    hold = hold_snapshot()[0]
    plan_path = boot.INSTALL / "plan.json"
    require(digest(hold) == HOLD_HASH and digest(root_bytes(plan_path, 0o444)) == BOOT_HASH, "Q102_DD_HOLD_OR_BOOT_CHANGED")
    boot_plan = boot.load_plan(plan_path)
    states = boot.inspect_units(boot_plan)
    boot.verify_shared(boot_plan)
    row = next(r for r in boot_plan["runners"] if r["scope"] == "QUALITY102_CAUSAL_V1")
    q102 = states["QUALITY102_CAUSAL_V1"]
    require(row["sha"] == Q102_SOURCE and q102["ActiveState"] in ("inactive", "failed")
            and q102["MainPID"] == "0" and q102["OrderPermitCurrent"], "Q102_DD_RUNNER_NOT_QUIESCENT")
    pending_meta, pending_raw = read_known_file(PENDING, 1000)
    require(pending_meta is not None, "Q102_DD_PENDING_REGISTRY_MISSING")
    pending = json.loads(pending_raw)
    require(pending.get("schema") == "disdex-pending-exposure/v1" and pending.get("accountScope") == "ASTER_FUTURES"
            and isinstance(pending.get("entries"), list) and all(r.get("status") == "RELEASED" for r in pending["entries"]),
            "Q102_DD_PENDING_EXPOSURE")
    return row["unit"]


def verify_writer_release():
    release = BASE / WRITER_SOURCE
    require(release.resolve() == release and root_bytes(release / ".disdex-release-sha", 0o444, gid=1000).decode().strip()
            == WRITER_SOURCE, "Q102_DD_WRITER_RELEASE_NOT_STAGED")
    manifest_raw = root_bytes(release / "docs/production/STABLE4_DD30_INTEGRATED_SOURCE_MANIFEST_20261123.json", 0o444, gid=1000)
    require(digest(manifest_raw) == MANIFEST_HASH, "Q102_DD_SOURCE_MANIFEST_CHANGED")
    sources = json.loads(manifest_raw)["sourceSha256"]
    for relative in (WITNESS, WRITER, "lib/aster-v3-client.ts", "lib/disdex-quality102-external-close.ts",
                     "lib/stable4-live-dd-writer.ts", "lib/stable4-live-manual-close.ts", "lib/stable4-live-accounting.ts"):
        require(digest(root_bytes(release / relative, 0o444, gid=1000)) == sources[relative],
                "Q102_DD_WRITER_SOURCE_CHANGED")
    return release


def signed_witness(release, *, source_sha=Q102_SOURCE, state_hash=Q102_STATE_HASH, fill_hash=FILL_HASH):
    # Both the operator witness and its venue client restrict the allowed signed methods.
    shell = ('set -ae; for f in /etc/disdex/disdex-v13d-v11eq-v96.env /etc/disdex/disdex-v12-pengu-v2-v52.env '
             '/etc/disdex/disdex-v12-v4.env; do . "$f"; done; set +a; '
             'export DISDEX_ASTER_GLOBAL_RATE_BUDGET_PATH=/var/lib/disdex/shared/aster-rate-budget.json; exec "$@"')
    args = ["/bin/bash", "-c", shell, "q102-external-close-witness", "/usr/sbin/runuser", "-u", "deploy", "--",
            "/usr/bin/node", "--import", "tsx", str(release / WITNESS), source_sha, state_hash, fill_hash]
    value = subprocess.run(args, cwd=release, capture_output=True, timeout=90)
    if value.returncode:
        code = (value.stderr.decode(errors="replace").strip().splitlines() or [""])[-1]
        if re.fullmatch(r"Q102_EXTERNAL_CLOSE_[A-Z_]{1,90}|ASTER_GLOBAL_RATE_BUDGET_[A-Z_]+(?::\d{1,9})?", code):
            raise RuntimeError(code)
        raise RuntimeError("Q102_DD_SIGNED_WITNESS_FAILED")
    require(0 < len(value.stdout) <= 2_000_000, "Q102_DD_WITNESS_SIZE")
    return json.loads(value.stdout)


def q102_dd_repair(repair, hold_snapshot, run_id, *, preview, reauthorize):
    require(repair == PLAN, "Q102_DD_EXACT_REPAIR_REQUIRED")
    release = verify_writer_release()
    inspect_unchanged(hold_snapshot)
    baseline_raw = root_bytes(BASELINE, 0o440, gid=1000)
    proof_before = root_bytes(PROOF, 0o444)
    writer_before = read_current_writer_unit()
    state_meta, state_before = read_known_file(Q102_STATE, 1000)
    require(state_meta is not None and state_meta["mode"] == 0o600 and state_meta["gid"] == 1000
            and digest(state_before) == Q102_STATE_HASH and digest(baseline_raw) == BASELINE_HASH
            and digest(proof_before) == OLD_PROOF_HASH and digest(writer_before) == OLD_WRITER_HASH,
            "Q102_DD_PRIOR_STATE_CHANGED")
    proof_meta = {"uid": 0, "gid": 0, "mode": 0o444}
    counters = {"ordersSent": 0, "cancelsSent": 0, "positionChangesSent": 0, "ordersEnabled": False}

    def prepare():
        proof, successor = validate_witness(json.loads(state_before), signed_witness(release), int(time.time() * 1000))
        inspect_unchanged(hold_snapshot)
        require(read_known_file(Q102_STATE, 1000) == (state_meta, state_before)
                and root_bytes(PROOF, 0o444) == proof_before and read_current_writer_unit() == writer_before,
                "Q102_DD_POST_WITNESS_STATE_CHANGED")
        next_proof = append_proof(json.loads(proof_before), json.loads(baseline_raw)["atMs"], proof, run_id)
        return successor, exact_json(next_proof)

    if preview:
        prepare()
        return {"status": "Q102_DD_EXTERNAL_CLOSE_PREFLIGHT_PASS", "sourceSha": WRITER_SOURCE,
                "q102SourceSha": Q102_SOURCE, "holdSha256": HOLD_HASH, **counters}
    known_writer = writer_unit(ACCOUNTING_SOURCE).encode()
    writer_next = known_writer.replace(WRITER.encode(), str(release / WRITER).encode()).replace(
        f"DISDEX_RUNTIME_COMMIT_SHA={ACCOUNTING_SOURCE}".encode(), f"DISDEX_RUNTIME_COMMIT_SHA={WRITER_SOURCE}".encode()
    )
    require(known_writer.count(WRITER.encode()) == 1 and writer_next != known_writer, "Q102_DD_WRITER_UNIT_CONTRACT")
    with repair_account_lease(run_id) as lease:
        state_next, proof_next = prepare()
        previous_dd = json.loads((DD_STATE / "dd-ledger.json").read_bytes())
        require(run("/usr/bin/systemctl", "is-active", DD_UNIT).strip() == "active"
                and run("/usr/bin/systemctl", "is-enabled", DD_UNIT).strip() == "enabled",
                "Q102_DD_PREVIOUS_WRITER_NOT_ACTIVE")
        reauthorize()
        lease.assert_held()
        save_previous_unit(writer_before, run_id)
        archive = RECOVERY / run_id
        for name, raw in (("q102.before.json", state_before), ("proof.before.json", proof_before),
                          ("q102.next.json", state_next), ("proof.next.json", proof_next)):
            with (archive / name).open("xb") as stream:
                os.fchmod(stream.fileno(), 0o400)
                stream.write(raw)
                stream.flush()
                os.fsync(stream.fileno())
        fd = os.open(archive, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
        try:
            run("/usr/bin/systemctl", "stop", DD_UNIT)
            require(run("/usr/bin/systemctl", "show", DD_UNIT, "-p", "MainPID", "--value").strip() == "0",
                    "Q102_DD_OLD_WRITER_NOT_QUIESCENT")
            lease.assert_held()
            reauthorize()
            require(read_known_file(Q102_STATE, 1000) == (state_meta, state_before)
                    and root_bytes(PROOF, 0o444) == proof_before and read_current_writer_unit() == writer_before,
                    "Q102_DD_PRECOMMIT_STATE_CHANGED")
            restore_one(PROOF, proof_next, proof_meta)
            restore_one(Q102_STATE, state_next, state_meta)
            replace_writer_unit(writer_before, writer_next)
            run("/usr/bin/systemctl", "daemon-reload")
            run("/usr/bin/systemctl", "start", DD_UNIT)
            pid = int(run("/usr/bin/systemctl", "show", DD_UNIT, "-p", "MainPID", "--value").strip())
            restarts, marks = observe_writer(ACCOUNTING_SOURCE, pid)
            argv = (Path("/proc") / str(pid) / "cmdline").read_bytes().split(b"\0")
            require(str(release / WRITER).encode() in argv, "Q102_DD_EFFECTIVE_WRITER_MISMATCH")
            current_dd = json.loads((DD_STATE / "dd-ledger.json").read_bytes())
            require(current_dd["state"]["updatedAt"] > previous_dd["state"]["updatedAt"]
                    and current_dd["liveEvidence"]["baselineAt"] == json.loads(baseline_raw)["atMs"]
                    and all(current_dd["state"]["runners"][runner]["maximumDd"] >= data["maximumDd"]
                            for runner, data in previous_dd["state"]["runners"].items()),
                    "Q102_DD_HISTORY_REGRESSED")
            inspect_unchanged(hold_snapshot)
            require(root_bytes(BASELINE, 0o440, gid=1000) == baseline_raw
                    and root_bytes(PROOF, 0o444) == proof_next and read_current_writer_unit() == writer_next
                    and read_known_file(Q102_STATE, 1000)[1] == state_next, "Q102_DD_COMMIT_READBACK_CHANGED")
            lease.assert_held()
        except BaseException:
            # Exact file rollback is safe with Q102 still stopped, even if the
            # executor lost its shared account lease during the writer audit.
            try:
                inspect_unchanged(hold_snapshot)
                run("/usr/bin/systemctl", "stop", DD_UNIT)
                current_unit = read_current_writer_unit()
                require(current_unit in (writer_before, writer_next), "Q102_DD_ROLLBACK_UNIT_CONFLICT")
                if current_unit == writer_next:
                    replace_writer_unit(writer_next, writer_before)
                for path, prior, successor, meta, owner in (
                    (Q102_STATE, state_before, state_next, state_meta, 1000), (PROOF, proof_before, proof_next, proof_meta, 0),
                ):
                    _, raw = read_known_file(path, owner)
                    require(raw in (prior, successor), "Q102_DD_ROLLBACK_FILE_CONFLICT")
                    if raw == successor:
                        restore_one(path, prior, meta)
                run("/usr/bin/systemctl", "daemon-reload")
                run("/usr/bin/systemctl", "start", DD_UNIT)
            except BaseException as error:
                raise Q102DdRollbackUnsettled("Q102_DD_ROLLBACK_UNSETTLED") from error
            raise
    # The existing service preflight acquires the account lock itself. Start it
    # only after the no-order transaction and the three signed DD marks commit.
    reauthorize()
    unit = inspect_unchanged(hold_snapshot)
    require(read_known_file(Q102_STATE, 1000)[1] == state_next, "Q102_DD_START_STATE_CHANGED")
    gate._validate_live_dd_observer(Q102_SOURCE, "Q102")
    run("/usr/bin/systemctl", "start", "--no-block", unit)
    return {"status": "Q102_DD_EXTERNAL_CLOSE_REPAIRED", "sourceSha": WRITER_SOURCE,
            "q102SourceSha": Q102_SOURCE, "holdSha256": HOLD_HASH, "pid": pid,
            "q102StartRequested": True, "restarts": restarts, "marks": marks, "proofSha256": digest(proof_next), **counters}


def validate_expired_repair_lease(value, now):
    require(isinstance(value, dict) and value.get("schema") == "disdex-account-lock/v1"
            and value.get("accountScope") == "ASTER_FUTURES"
            and value.get("ownerId") == "STABLE4_ASTER_CAPACITY:" + COMMITTED_RUN
            and value.get("reservations") == [] and type(value.get("expiresAt")) is int
            and 0 < value["expiresAt"] < now, "Q102_DD_ORPHAN_LEASE_INELIGIBLE")


def require_repair_process_absent():
    for path in Path("/proc").glob("[0-9]*/cmdline"):
        try:
            args = path.read_bytes().split(b"\0")
        except (FileNotFoundError, ProcessLookupError):
            continue
        require(not (COMMITTED_RUN.encode() in args and any(b"STABLE4_ASTER_CAPACITY:" in arg for arg in args)),
                "Q102_DD_ORPHAN_COORDINATOR_RUNNING")


def archive_expired_repair_lease(plan, hold_snapshot, run_id, *, preview, reauthorize):
    require(plan == ORPHAN_PLAN and re.fullmatch(r"[0-9]{1,20}", run_id), "Q102_DD_EXACT_ORPHAN_PLAN_REQUIRED")
    archive = RECOVERY / COMMITTED_RUN
    gate.trusted_dir(archive, 0o700)
    hold = hold_snapshot()[0]
    require(digest(hold) == HOLD_HASH, "Q102_DD_ORPHAN_HOLD_CHANGED")
    metadata, original = read_known_file(SHARED_LOCK, 1000)
    require(metadata == {"uid": 1000, "gid": 1000, "mode": 0o600, "sha256": EXPIRED_LEASE},
            "Q102_DD_ORPHAN_LOCK_CHANGED")
    validate_expired_repair_lease(json.loads(original), gate._now_ms())
    require_repair_process_absent()
    proof = root_bytes(PROOF, 0o444)
    require(digest(proof) == COMMITTED_PROOF and root_bytes(archive / "proof.next.json", 0o400) == proof
            and digest(root_bytes(BASELINE, 0o440, gid=1000)) == BASELINE_HASH, "Q102_DD_ORPHAN_COMMIT_EVIDENCE_CHANGED")
    gate._validate_live_dd_observer(Q102_SOURCE, "Q102")
    _, pending_bytes = read_known_file(PENDING, 1000)
    pending = json.loads(pending_bytes)
    require(pending.get("schema") == "disdex-pending-exposure/v1" and pending.get("accountScope") == "ASTER_FUTURES"
            and isinstance(pending.get("entries"), list) and all(row.get("status") == "RELEASED" for row in pending["entries"]),
            "Q102_DD_ORPHAN_PENDING_EXPOSURE")
    marks = [gate._safe_flat_get(BASE / WRITER_SOURCE) for _ in range(3)]
    require(len({mark["observedAt"] for mark in marks}) == 3
            and read_known_file(PENDING, 1000)[1] == pending_bytes
            and hold_snapshot()[0] == hold and root_bytes(PROOF, 0o444) == proof
            and read_known_file(SHARED_LOCK, 1000) == (metadata, original),
            "Q102_DD_ORPHAN_RECONCILIATION_CHANGED")
    require_repair_process_absent()
    if not preview:
        reauthorize()
        destination = archive / f"expired-account-lease-{run_id}.json"
        require(not destination.exists() and not destination.is_symlink()
                and read_known_file(SHARED_LOCK, 1000) == (metadata, original), "Q102_DD_ORPHAN_ARCHIVE_CONFLICT")
        os.rename(SHARED_LOCK, destination)
        os.chown(destination, 0, 0)
        sync_directory(archive)
        sync_directory(SHARED_LOCK.parent)
        require(root_bytes(destination, 0o600) == original, "Q102_DD_ORPHAN_ARCHIVE_READBACK")
    return {"status": "Q102_DD_EXPIRED_LEASE_PREFLIGHT_PASS" if preview else "Q102_DD_EXPIRED_LEASE_ARCHIVED",
            "repairRunId": COMMITTED_RUN, "signedReads": len(marks), "holdSha256": HOLD_HASH,
            "ordersEnabled": False, "ordersSent": 0, "cancelsSent": 0, "positionChangesSent": 0}

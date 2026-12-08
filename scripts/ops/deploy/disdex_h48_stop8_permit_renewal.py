"""Renew only the committed H48 STOP8 authority with a fresh signed claim."""
from copy import deepcopy
import fcntl
import json
import os
from pathlib import Path
import re
import stat
import sys

from disdex_aster_capacity_account_lease import account_lease
from disdex_aster_capacity_recovery_files import read_known_file, restore_one
from disdex_h48_stop8_permit_commit import (
    AUTHORITY, CAPACITY_HYPE, CAPACITY_V4, STATE, ZERO_MUTATIONS,
    current_hold_digest, gate, inspect_capacity_sources, prepare,
)
import disdex_stable4_pinned_boot_restore as boot


def validate_extension(previous, successor, now):
    gate.require(previous.keys() == successor.keys()
                 and all(previous[k] == successor[k] for k in previous if k not in ("issuedAt", "expiresAt"))
                 and all(type(row.get(k)) is int for row in (previous, successor) for k in ("issuedAt", "expiresAt"))
                 and previous["issuedAt"] < successor["issuedAt"] <= now < previous["expiresAt"] < successor["expiresAt"]
                 and successor["expiresAt"] - successor["issuedAt"] <= 86_400_000,
                 "H48_RENEWAL_CHANGED_AUTHORITY_OR_WINDOW")


def rebind_boot(plan, permit_path, previous_digest, successor_digest):
    result = deepcopy(plan)
    rows = [r for r in result["runners"] if r["scope"] == "HYPE_TREND_LONG"]
    gate.require(len(rows) == 1 and rows[0]["sha"] == CAPACITY_HYPE, "H48_RENEWAL_BOOT_SCOPE_INVALID")
    artifacts = rows[0]["artifacts"]
    gate.require([r for r in artifacts if r[0] == permit_path] == [[permit_path, previous_digest]],
                 "H48_RENEWAL_BOOT_PERMIT_MISMATCH")
    artifacts[artifacts.index([permit_path, previous_digest])] = [permit_path, successor_digest]
    return result


def verify_flat_state(source):
    journal, _ = gate.read_json(STATE / "live" / source / "journal.json")
    gate.require(journal.get("sourceSha") == source and journal.get("mode") == "FLAT"
                 and journal.get("position") is None and journal.get("pending") is None,
                 "H48_RENEWAL_LOCAL_POSITION_OR_PENDING")
    pending, _ = gate.read_json(Path("/var/lib/disdex/shared/pending-exposure.json"))
    updated = pending.get("updatedAt")
    gate.require(pending.get("schema") == "disdex-pending-exposure/v1"
                 and pending.get("accountScope") == "ASTER_FUTURES"
                 and type(updated) is int and -1000 <= gate._now_ms() - updated <= 900_000
                 and isinstance(pending.get("entries"), list)
                 and all(row.get("status") == "RELEASED" for row in pending["entries"]),
                 "H48_RENEWAL_PENDING_EXPOSURE_NOT_PROVED_FLAT")


def renew(source, plan_hash, goal, run, v4_proof, token):
    inspect_capacity_sources(source, v4_proof)
    permit_path = AUTHORITY / f"{source}.order-enable.json"
    boot_path = boot.INSTALL / "plan.json"
    boot_plan = boot.load_plan(boot_path)
    hold = current_hold_digest(source)
    boot.verify_shared(boot_plan)
    states = boot.verify_units(boot_plan)
    hype = states["HYPE_TREND_LONG"]
    gate.require(hype["ActiveState"] == "active" and hype["SubState"] == "running" and int(hype["MainPID"]) > 0,
                 "H48_RENEWAL_HYPE_NOT_RUNNING")
    gate._validate_live_dd_observer(source, "HYPE")
    permit_meta, permit_before = read_known_file(permit_path, 0)
    boot_meta, boot_before = read_known_file(boot_path, 0)
    gate.require(permit_meta is not None and boot_meta is not None
                 and all(meta["gid"] == 0 and meta["mode"] == 0o444 for meta in (permit_meta, boot_meta))
                 and json.loads(boot_before) == boot_plan and boot_plan["holdSha256"] == hold,
                 "H48_RENEWAL_COMMITTED_FILES_UNTRUSTED")
    with account_lease(CAPACITY_V4, run) as lease:
        verify_flat_state(source)
        signed = gate._safe_flat_get(gate.RELEASE_ROOT / source)
        verify_flat_state(source)
        body, digest, expiry = prepare(source, plan_hash, goal, run, hold, token)
        validate_extension(json.loads(permit_before), json.loads(body), gate._now_ms())
        successor = rebind_boot(boot_plan, str(permit_path), permit_meta["sha256"], digest)
        boot_next = gate.canonical(successor)
        receipts = boot.OPS / "h48-stop8-permit-renewals"
        receipts.mkdir(mode=0o700, exist_ok=True)
        gate.trusted_dir(receipts, 0o700)
        report = receipts / run
        report.mkdir(mode=0o700)
        for name, raw in (("boot.before.json", boot_before), ("permit.before.json", permit_before),
                          ("boot.next.json", boot_next), ("permit.next.json", body)):
            gate.install_exact(report / name, raw, mode=0o400)
        gate.require(boot.verify_units(boot_plan) == states and current_hold_digest(source) == hold
                     and permit_path.read_bytes() == permit_before and boot_path.read_bytes() == boot_before,
                     "H48_RENEWAL_STATE_CHANGED")
        lease.assert_held()
        try:
            restore_one(permit_path, body, permit_meta)
            restore_one(boot_path, boot_next, boot_meta)
            gate.require(permit_path.read_bytes() == body and boot_path.read_bytes() == boot_next
                         and boot.verify_units(successor) == states and current_hold_digest(source) == hold,
                         "H48_RENEWAL_POST_COMMIT_INVALID")
            boot.verify_shared(successor)
            lease.assert_held()
        except BaseException:
            lease.assert_held()
            for path, previous, replacement, meta in ((boot_path, boot_before, boot_next, boot_meta),
                                                        (permit_path, permit_before, body, permit_meta)):
                current = path.read_bytes()
                gate.require(current in (previous, replacement), "H48_RENEWAL_ROLLBACK_CONFLICT")
                if current == replacement:
                    restore_one(path, previous, meta)
            raise
    return {"status": "H48_STOP8_SCOPED_PERMIT_RENEWED", "sourceSha": source, "planSha256": plan_hash,
            "permitSha256": digest, "permitExpiresAt": expiry, "bootPlanSha256": gate.sha256(boot_next),
            "killSwitchSha256": hold, "pid": int(hype["MainPID"]), "signedFlat": signed, **ZERO_MUTATIONS}


if __name__ == "__main__":
    try:
        source, plan, goal, run, proof = sys.argv[1:]
        gate.require(os.geteuid() == 0 and re.fullmatch(r"[0-9]{1,20}", run)
                     and Path(__file__).parent == boot.OPS / "h48-stop8-certificate-staging" / run,
                     "H48_RENEWAL_INVOCATION_INVALID")
        token = sys.stdin.buffer.read(16_385)
        gate.require(0 < len(token) <= 16_384, "H48_RENEWAL_TOKEN_INVALID")
        boot.trusted(gate.EXECUTION_LOCK)
        with os.fdopen(os.open(gate.EXECUTION_LOCK, os.O_RDONLY | os.O_NOFOLLOW), "rb") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            print(json.dumps(renew(source, plan, goal, run, json.loads(proof), token)), flush=True)
    except Exception as exc:
        reason = str(exc)
        sys.exit(reason if re.fullmatch(r"[A-Z][A-Z_0-9:]{3,130}", reason) else "H48_RENEWAL_TRANSACTION_BLOCKED")

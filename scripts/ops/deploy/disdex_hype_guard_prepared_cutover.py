"""Validate a private H48 STOP8 permit before the scoped LIVE replacement."""
import json
import os
from pathlib import Path
import secrets

import disdex_runner_scoped_order_enable as gate
from disdex_aster_capacity_config_packet import immutable_bytes, sync_directory
from disdex_aster_capacity_joint_approval import HYPE_GOAL, PUBLIC_KEY
from disdex_aster_capacity_recovery_files import read_known_file
from disdex_h48_stop8_preactivation import AUTHORITY, STATE

PREVIOUS = "c5b94b99d83ceac8f64b37bddb6318f8008b50fe"
SOURCE = "83a59606dbd20a216017b8eb10e2c7ecae40bfa0"
SCOPE = "HYPE_TREND_LONG"
PREP_RUN = "50303807186"
CERT_PLAN = "6d3036277c854b1a4e23589d873202213e97fa2e3347cedd8405cbd54b7fd8b0"
PRIVATE_PERMIT = "bd33b0c3898bfebbbed85efc4595d0518c2554de571004404297ae47eeddea20"
SIGNED_RECEIPT = Path("/var/lib/disdex/unified-deploy/h48-stop8-issuance") / (SOURCE + ".json")
PACKET_DIR = Path("/var/lib/disdex/unified-deploy/aster-capacity-prepared-hype-permits") / (SOURCE + "-" + PREP_RUN)
PERMIT_PATH = AUTHORITY / (SOURCE + ".order-enable.json")
JOURNAL = STATE / "live" / SOURCE / "journal.json"
PENDING = Path("/var/lib/disdex/shared/pending-exposure.json")


def verify_flat_pending(now):
    value, _ = gate.read_json(PENDING)
    updated = value.get("updatedAt")
    entries = value.get("entries")
    gate.require(value.get("schema") == "disdex-pending-exposure/v1"
                 and value.get("accountScope") == "ASTER_FUTURES"
                 and type(updated) is int and 0 < updated <= now + 1_000 and now - updated <= 900_000
                 and isinstance(entries, list)
                 and all(isinstance(row, dict) and row.get("status") == "RELEASED" for row in entries),
                 "H48_GUARD_PENDING_EXPOSURE_NOT_PROVED_FLAT")


def private_permit(*, v4, hold, now):
    gate.trusted_dir(PACKET_DIR, 0o700)
    gate.require(PACKET_DIR.resolve() == PACKET_DIR, "H48_GUARD_PRIVATE_PACKET_PATH_CHANGED")
    receipt = json.loads(immutable_bytes(PACKET_DIR / "receipt.json", 0o400))
    expected = {"status": "H48_CAPACITY_PERMIT_PREPARED_WITHOUT_ACTIVATION", "sourceSha": SOURCE,
                "planSha256": CERT_PLAN, "companionV4Sha": v4, "approvalId": HYPE_GOAL, "runId": PREP_RUN,
                "killSwitchSha256": hold, "permitSha256": PRIVATE_PERMIT, "ordersEnabled": False,
                "orderPermitIssued": False, "ordersSent": 0, "cancelsSent": 0, "positionChangesSent": 0}
    gate.require(all(receipt.get(key) == value for key, value in expected.items()), "H48_GUARD_PRIVATE_RECEIPT_CHANGED")
    raw = immutable_bytes(PACKET_DIR / "hype-permit.json", 0o400)
    permit = json.loads(raw)
    fields = {"schema": "disdex-h48-stop8-scoped-order-permit/v2", "approvedSha": SOURCE,
              "planSha256": CERT_PLAN, "killSwitchSha256": hold, "approvalId": HYPE_GOAL,
              "scope": SCOPE, "ordersEnabled": True}
    expected_expiry = receipt.get("permitExpiresAt")
    gate.require(gate.sha256(raw) == PRIVATE_PERMIT and all(permit.get(k) == v for k, v in fields.items())
                 and type(expected_expiry) is int and expected_expiry == permit.get("expiresAt")
                 and now + 600_000 < expected_expiry, "H48_GUARD_PRIVATE_PERMIT_INVALID")
    certificate = immutable_bytes(AUTHORITY / (SOURCE + ".json"), 0o444)
    receipt = immutable_bytes(SIGNED_RECEIPT, 0o444)
    public = immutable_bytes(PUBLIC_KEY, 0o444)
    plan_raw = immutable_bytes(AUTHORITY / (SOURCE + ".plan.json"), 0o444)
    plan = json.loads(plan_raw)
    economic = {"sourceSha": SOURCE, "targetHypeGross": 1.5, "sizingAccount": "ASTER_FUTURES",
                "sizingAsset": "USDT", "holdHours": 48, "stopTriggerPct": 8, "stopReduceOnly": True,
                "stopOrderType": "STOP_MARKET", "residentStopRequired": True,
                "policy": "H48_R4_RESIDENT_STOP8", "killSwitchSha256": hold}
    gate.require(gate.sha256(plan_raw) == CERT_PLAN and all(plan.get(k) == v for k, v in economic.items()),
                 "H48_GUARD_CERTIFICATE_TERMS_CHANGED")
    authority = {PERMIT_PATH: gate.sha256(raw), AUTHORITY / (SOURCE + ".json"): gate.sha256(certificate),
                 SIGNED_RECEIPT: gate.sha256(receipt), PUBLIC_KEY: gate.sha256(public)}
    return raw, authority


def read_flat_journal(source):
    gate.require(source in (PREVIOUS, SOURCE), "H48_GUARD_JOURNAL_IDENTITY_INVALID")
    path = STATE / "live" / source / "journal.json"
    meta, raw = read_known_file(path, 1000)
    gate.require(raw is not None and meta["uid"] == meta["gid"] == 1000,
                 "H48_GUARD_JOURNAL_UNTRUSTED")
    value = json.loads(raw)
    gate.require(value.get("schema") == "disdex-h48-native-execution-journal/v1"
                 and value.get("sourceSha") == source and value.get("mode") == "FLAT"
                 and all(value.get(key) is None for key in ("position", "pending", "reviewReason")),
                 "H48_GUARD_JOURNAL_NOT_FLAT")
    return value


def empty_successor_journal():
    for family in ("live", "stop8", "stop8-retirement"):
        folder = STATE / family / SOURCE
        meta = folder.lstat()
        gate.require(folder.is_dir() and not folder.is_symlink() and folder.resolve() == folder
                     and meta.st_uid == meta.st_gid == 1000 and meta.st_mode & 0o777 == 0o700
                     and not any(folder.iterdir()), "H48_GUARD_SUCCESSOR_STATE_NOT_EMPTY")


def install_prepared_permit(raw):
    """Publish only the root-produced bytes through a single atomic link."""
    gate.trusted_dir(AUTHORITY)
    gate.require(gate.sha256(raw) == PRIVATE_PERMIT, "H48_GUARD_PRIVATE_PERMIT_INVALID")
    temporary = AUTHORITY / ("." + SOURCE + ".permit-" + secrets.token_hex(12))
    try:
        gate.install_exact(temporary, raw)
        os.link(temporary, PERMIT_PATH, follow_symlinks=False)
        sync_directory(AUTHORITY)
        gate.require(immutable_bytes(PERMIT_PATH, 0o444) == raw, "H48_GUARD_PERMIT_READBACK_FAILED")
    finally:
        temporary.unlink(missing_ok=True)

"""Publish the two Runner authorities while the venue account lease stays held."""
import json
import os
from pathlib import Path
import tempfile

import disdex_aster_capacity_cutover_preflight as capacity
from disdex_aster_capacity_boot_plan import H48_AUTHORITY
from disdex_aster_capacity_config_packet import immutable_bytes, sync_directory
import disdex_runner_scoped_order_enable as gate


def publish_exact(path, raw):
    gate.trusted_dir(path.parent)
    gate.require(path.parent.resolve() == path.parent, "CAPACITY_COMMIT_AUTHORITY_PATH_UNTRUSTED")
    fd, name = tempfile.mkstemp(prefix=".capacity-authority-", dir=path.parent)
    temporary = Path(name)
    try:
        with os.fdopen(fd, "wb") as stream:
            os.fchmod(stream.fileno(), 0o444)
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        os.link(temporary, path, follow_symlinks=False)
        sync_directory(path.parent)
        gate.require(immutable_bytes(path, 0o444) == raw, "CAPACITY_COMMIT_AUTHORITY_READBACK_INVALID")
    finally:
        temporary.unlink(missing_ok=True)


def checked_authorities(bundle_digest, hype_source, marker_raw, hype_raw, boot_raw):
    gate.require(gate.SHA256_RE.fullmatch(bundle_digest) and gate.SHA_RE.fullmatch(hype_source),
                 "CAPACITY_COMMIT_AUTHORITY_IDENTITY_INVALID")
    marker, hype, boot = map(json.loads, (marker_raw, hype_raw, boot_raw))
    hold = boot["holdSha256"]
    gate.require(gate.SHA256_RE.fullmatch(hold)
                 and marker.get("schema") == "disdex-runner-bundle-activation/v1"
                 and marker.get("executionPlanSha256") == bundle_digest and marker.get("active") is True
                 and hype.get("schema") == "disdex-h48-stop8-scoped-order-permit/v2"
                 and hype.get("scope") == "HYPE_TREND_LONG" and hype.get("approvedSha") == hype_source
                 and hype.get("policy") == "H48_R4_RESIDENT_STOP8" and hype.get("ordersEnabled") is True
                 and marker.get("killSwitchSha256") == hype.get("killSwitchSha256") == hold,
                 "CAPACITY_COMMIT_AUTHORITY_MISMATCH")
    marker_path = gate.PERMIT_ROOT / "bundles" / (bundle_digest + ".active.json")
    hype_path = H48_AUTHORITY / (hype_source + ".order-enable.json")
    marker_hash, hype_hash = map(gate.sha256, (marker_raw, hype_raw))
    scopes = {row["scope"]: row for row in boot["runners"]}
    gate.require(len(scopes) == len(boot["runners"]) and scopes.keys() == set(capacity.boot.TAGS),
                 "CAPACITY_COMMIT_SCOPE_MISMATCH")
    for scope, row in scopes.items():
        authority, digest = (hype_path, hype_hash) if scope == "HYPE_TREND_LONG" else (marker_path, marker_hash)
        gate.require(dict(row["artifacts"]).get(authority.as_posix()) == digest,
                     "CAPACITY_COMMIT_BOOT_AUTHORITY_MISMATCH:" + scope)
    return {hype_path: hype_raw, marker_path: marker_raw}


def publish_joint_authority(lease, bundle_digest, hype_source, marker, hype_permit, before, successor,
                            *, authorize, recheck_safety, confirm_tick=None):
    """The caller owns the deployment lock and must explicitly release the account lease.

    `authorize` checks and consumes both signatures over the exact whole cutover plan.
    `recheck_safety` verifies the freshly signed flat account, all seven candidate
    processes, no predecessors, the held risk controls, and the recovered configuration.
    """
    documents = checked_authorities(bundle_digest, hype_source, marker, hype_permit, successor)
    boot_path = capacity.boot.INSTALL / "plan.json"
    capacity.boot.trusted(boot_path)
    gate.require(before != successor and boot_path.read_bytes() == before,
                 "CAPACITY_COMMIT_BOOT_PREDECESSOR_CHANGED")
    gate.require(not any(path.exists() or path.is_symlink() for path in documents),
                 "CAPACITY_COMMIT_AUTHORITY_ALREADY_PRESENT")
    lease.assert_held()
    recheck_safety()
    authorize()
    lease.assert_held()
    try:
        for path, raw in documents.items():
            publish_exact(path, raw)
        recheck_safety()
        lease.assert_held()
        tick_check = {} if confirm_tick is None else {"confirm_tick": confirm_tick}
        boot_digest = capacity.rotate_boot_plan(successor, expected_previous=gate.sha256(before), **tick_check)
        gate.require(boot_digest == gate.sha256(successor), "CAPACITY_COMMIT_BOOT_PROOF_INVALID")
        lease.assert_held()
    except BaseException:
        lease.assert_held()
        current = boot_path.read_bytes()
        if current == successor:
            gate.require(all(immutable_bytes(path, 0o444) == raw for path, raw in documents.items()),
                         "CAPACITY_COMMIT_PARTIAL_AUTHORITY_NEEDS_RECONCILIATION")
            return {"status": "CAPACITY_JOINT_AUTHORITY_AUDIT_REQUIRED", "bootPlanSha256": gate.sha256(successor)}
        gate.require(current == before, "CAPACITY_COMMIT_UNKNOWN_BOOT_NEEDS_RECONCILIATION")
        for path, raw in reversed(documents.items()):
            if path.exists() or path.is_symlink():
                gate.require(immutable_bytes(path, 0o444) == raw, "CAPACITY_COMMIT_ROLLBACK_AUTHORITY_CHANGED")
                path.unlink()
                sync_directory(path.parent)
        raise
    return {"status": "CAPACITY_JOINT_AUTHORITY_COMMITTED", "bootPlanSha256": boot_digest}

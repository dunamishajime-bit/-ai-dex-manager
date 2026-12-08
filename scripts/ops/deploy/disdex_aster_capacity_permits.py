"""Prepare exact STABLE4 permits in a private Root transaction.

An activation controller must independently validate this packet and the
candidate runtime before publishing any permit to the live permit directory.
This command cannot change a unit, activate a bundle, or publish a live permit.
"""
from __future__ import annotations

import argparse
import fcntl
import json
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile

import disdex_aster_capacity_cutover_preflight as capacity
from disdex_owner_approval import verify
import disdex_runner_scoped_order_enable as gate


PREPARED_ROOT = capacity.boot.OPS / "aster-capacity-prepared-permits"
OWNER_STORE = Path("/home/deploy/disdex-ui/shared/data/deploy-approvals.json")
PUBLIC_KEY = capacity.boot.OPS / "owner-approval-public.pem"
V4 = "V12_V4"
SAFETY = {"globalHold": "must_remain_active", "residentStop": "preserve",
          "h48": "separate_exact_scope", "rollback": "require_original_authority"}
COUNTERS = {"ordersSent": 0, "cancelsSent": 0, "positionChangesSent": 0}


def build_plan(inputs_raw, current):
    inputs = json.loads(inputs_raw)
    capacity.validate(inputs, current)
    predecessors = {row["scope"]: row for row in current["runners"]}
    releases = inputs["releases"]
    inputs_hash = gate.sha256(inputs_raw)
    rows = []
    for name, spec in sorted(gate.RUNNER_SPECS.items()):
        before = predecessors[name]
        after = releases["v4" if name == V4 else "peers"]["sha"]
        permit, proof = next((path, checksum) for path, checksum in before["artifacts"]
                             if path.endswith(".order-enable.json"))
        gate.require(Path(permit) == gate.permit_path(name, before["sha"])
                     and gate.SHA256_RE.fullmatch(proof), "CAPACITY_PREDECESSOR_PERMIT_PATH")
        row = {"runner": name, "scope": spec["scope"], "operation": spec["operation"],
               "sourceSha": after, "unitTemplate": spec["unit_template"],
               "previousSourceSha": before["sha"], "previousUnit": before["unit"],
               "previousPermitSha256": proof}
        row["planSha256"] = gate.sha256(gate.canonical({
            "runner": row, "capacityInputsSha256": inputs_hash,
            "globalHoldSha256": inputs["globalHoldSha256"],
        }))
        rows.append(row)
    return {
        "schema": "STABLE4_RUNNER_BUNDLE_MANIFEST_V1", "sourceSha": releases["v4"]["sha"],
        "scope": gate.BUNDLE_SCOPE, "operation": gate.BUNDLE_OPERATION, "ordersEnabled": True,
        "safety": SAFETY, "runners": rows, "capacityInputsSha256": inputs_hash,
        "previousBootPlanSha256": inputs["previousBootPlanSha256"],
        "globalHoldSha256": inputs["globalHoldSha256"], "preparationOnly": True,
    }


def check_plan(plan_raw, inputs_raw, current):
    expected = build_plan(inputs_raw, current)
    gate.require(plan_raw == gate.canonical(expected), "CAPACITY_PERMIT_PLAN_CONTENT_CHANGED")
    return expected


def authorize(token, plan_hash, approval, run_id):
    now = gate._now_ms()
    owner = gate._read_bundle_approval_store(OWNER_STORE, approval, run_id=run_id, now_ms=now)
    claim = owner.get("goalActiveClaim")
    gate.require(owner.get("goal") and isinstance(claim, dict)
                 and 0 <= now - claim["claimedAt"] <= 300_000, "CAPACITY_PERMIT_PURPOSE_REQUIRED")
    gate.root_immutable(PUBLIC_KEY)
    payload = verify(token, PUBLIC_KEY, gate.REPO, claim["candidateSha"], gate.BUNDLE_SCOPE,
                     gate.OWNER, plan_hash, now=now // 1000, orders_enabled=True)
    return owner, payload


def prior_permission_expiry(plan, now):
    """Revalidate the currently usable permissions and cap replacement expiry."""
    expiries = {}
    for row in plan["runners"]:
        scope = row["runner"]
        path = gate.permit_path(scope, row["previousSourceSha"])
        gate.root_immutable(path)
        raw = path.read_bytes()
        gate.require(gate.sha256(raw) == row["previousPermitSha256"], "CAPACITY_CURRENT_PERMIT_CHANGED:" + scope)
        value = json.loads(raw)
        expiry = value.get("expiresAt")
        gate.require(value.get("ordersEnabled") is True and value.get("approvedSha") == row["previousSourceSha"]
                     and value.get("runner") == value.get("scope") == scope
                     and value.get("operation") == row["operation"] and type(expiry) is int and expiry > now + 120_000
                     and value.get("killSwitchSha256") == plan["globalHoldSha256"],
                     "CAPACITY_CURRENT_PERMIT_INVALID:" + scope)
        expiries[scope] = expiry
    return expiries


def prepare_permit_documents(plan, plan_hash, approval, hold, expiries, nonce_hash, now):
    out = {}
    for row in plan["runners"]:
        name = row["runner"]
        permit = gate.build_runner_permit(
            approval_record=approval, runner=name, source_sha=row["sourceSha"],
            plan_sha256=row["planSha256"], scope=row["scope"], operation=row["operation"],
            kill_switch=hold, kill_switch_sha256=plan["globalHoldSha256"], nonce_sha256=nonce_hash,
            issued_at=now, expires_at=min(expiries[name], now + 30 * 86_400_000),
        )
        permit["schema"] = gate.BUNDLE_PERMIT_SCHEMA
        permit["bundleActivationPlanSha256"] = plan_hash
        out[f"{name}.json"] = gate.canonical(permit)
    return out


def publish_preparation(dest, documents, receipt):
    gate.trusted_dir(PREPARED_ROOT.parent)
    if not PREPARED_ROOT.exists():
        PREPARED_ROOT.mkdir(mode=0o700)
    gate.trusted_dir(PREPARED_ROOT, 0o700)
    gate.require(dest.parent == PREPARED_ROOT and re.fullmatch(r"[0-9a-f]{64}-[0-9]{1,20}", dest.name)
                 and not dest.exists() and not dest.is_symlink(), "CAPACITY_PREPARATION_EXISTS")
    temporary = Path(tempfile.mkdtemp(prefix=".prepare-", dir=PREPARED_ROOT))
    try:
        for filename, raw in documents.items():
            gate.require(re.fullmatch(r"[A-Z_0-9]+\.json", filename), "CAPACITY_PREPARATION_FILE_INVALID")
            gate.install_exact(temporary / filename, raw, mode=0o400)
        gate.install_exact(temporary / "receipt.json", gate.canonical(receipt), mode=0o400)
        capacity.fsync_directory(temporary)
        os.rename(temporary, dest)
        capacity.fsync_directory(PREPARED_ROOT)
    finally:
        if temporary.exists():
            shutil.rmtree(temporary)


def prepare(plan_raw, inputs_raw, approval, run_id, token):
    plan_hash = gate.sha256(plan_raw)
    owner, signature = authorize(token, plan_hash, approval, run_id)
    inputs = json.loads(inputs_raw)
    current = capacity.read_current(inputs)
    plan = check_plan(plan_raw, inputs_raw, current)
    audit = capacity.preflight(inputs)
    gate.require(audit["currentScopes"] == sorted(capacity.boot.TAGS)
                 and set(audit["stagedSource"].values()) == {"VERIFIED"}, "CAPACITY_PREPARATION_SOURCES_NOT_VERIFIED")
    hold, hold_raw, hold_hash = gate._read_hold_for_source(plan["sourceSha"])
    gate.require(hold_hash == plan["globalHoldSha256"], "CAPACITY_PREPARATION_HOLD_CHANGED")
    now = gate._now_ms()
    expiries = prior_permission_expiry(plan, now)
    nonce_hash = gate.sha256(signature["nonce"].encode("ascii"))
    documents = prepare_permit_documents(plan, plan_hash, owner, hold, expiries, nonce_hash, now)
    _, latest = authorize(token, plan_hash, approval, run_id)
    gate.require(latest == signature and gate._read_hold_for_source(plan["sourceSha"])[1] == hold_raw,
                 "CAPACITY_PREPARATION_PROOF_CHANGED")
    dest = PREPARED_ROOT / f"{plan_hash}-{run_id}"
    receipt = {
        "status": "ASTER_CAPACITY_PERMITS_PREPARED_WITHOUT_ACTIVATION", "ordersEnabled": False,
        "livePermitsPublished": False, "bundlePlanSha256": plan_hash, "approvalId": approval,
        "controlSha": signature["sourceSha"], "runId": run_id, "preparedAt": now,
        "globalHoldSha256": hold_hash, "existingHypePermitCurrent": audit["existingHypePermitCurrent"],
        "documentsSha256": {name: gate.sha256(raw) for name, raw in documents.items()},
        **COUNTERS,
    }
    publish_preparation(dest, documents, receipt)
    return receipt


def main():
    parser = argparse.ArgumentParser()
    actions = parser.add_mutually_exclusive_group(required=True)
    actions.add_argument("--render", action="store_true")
    actions.add_argument("--prepare", action="store_true")
    parser.add_argument("--inputs", type=Path, required=True)
    parser.add_argument("--boot-plan", type=Path)
    parser.add_argument("--plan", type=Path)
    parser.add_argument("--approval-id")
    parser.add_argument("--run-id")
    args = parser.parse_args()
    if args.render:
        raw = args.inputs.read_bytes()
        before = args.boot_plan.read_bytes()
        gate.require(gate.sha256(before) == json.loads(raw)["previousBootPlanSha256"],
                     "CAPACITY_BOOT_PLAN_CHANGED")
        sys.stdout.buffer.write(gate.canonical(build_plan(raw, json.loads(before))))
        return
    gate.require(os.geteuid() == 0, "ROOT_REQUIRED")
    for path in (args.inputs, args.plan):
        gate.root_immutable(path)
    capacity.boot.trusted(gate.EXECUTION_LOCK)
    with os.fdopen(os.open(gate.EXECUTION_LOCK, os.O_RDONLY | os.O_NOFOLLOW), "rb") as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        receipt = prepare(args.plan.read_bytes(), args.inputs.read_bytes(), args.approval_id, args.run_id,
                          sys.stdin.buffer.read(16385).strip())
    print(json.dumps(receipt, sort_keys=True), flush=True)


if __name__ == "__main__":
    try:
        main()
    except (OSError, RuntimeError, ValueError, TypeError, KeyError) as exc:
        message = str(exc)
        safe = message if re.fullmatch(r"[A-Z][A-Z0-9_]+(?::[A-Za-z0-9_.@/-]+)?", message) else type(exc).__name__
        sys.exit("CAPACITY_PERMIT_PREPARATION_BLOCKED:" + safe)

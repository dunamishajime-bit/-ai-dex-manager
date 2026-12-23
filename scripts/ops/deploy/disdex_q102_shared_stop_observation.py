"""Install a read-only Q102 STOP projection in the existing single writer."""
import argparse
import json
import os
from pathlib import Path
import re
import sys
import time

import disdex_q102_protected_stop_cutover as q102
import disdex_runner_scoped_order_enable as gate
import disdex_stable4_pinned_boot_restore as boot
from disdex_aster_capacity_account_lease import account_lease
from disdex_aster_capacity_joint_approval import NONCES, PUBLIC_KEY
from disdex_aster_capacity_recovery_files import read_known_file
from disdex_owner_approval import acquire_deployment_lock, verify

GOAL = "8b007d5a-f46c-4752-9f71-70d3967712c0"
OPERATION = "ALL_RUNNERS_LIVE_RESTORE"
SCOPE = "FULL_PROJECT"
FINGERPRINT = "6d71ee73617c574a7018878d803df5c1cca5ef4b5ac70498aca408ee11037be8"
WRITER_SHA = "2737c30e1f6d014d24a2c6d025e7f91332bf7962"
WRITER = f"disdex-shared-crypto-risk@{WRITER_SHA}.service"
BASE_UNIT = Path("/etc/systemd/system/disdex-shared-crypto-risk@.service")
CERTIFIED = BASE_UNIT.parent / f"{WRITER}.d/60-certified-no-order-scope.conf"
DROPIN = CERTIFIED.with_name("61-q102-stop-observation.conf")
MODULE = boot.RELEASES / WRITER_SHA / "lib/resident-stop-observation.ts"
ARTIFACTS = Path("/etc/disdex/q102-shared-stop-observation")
OBS = Path("/var/lib/disdex/shared/resident-stop-observation.json")
RISK = Path("/var/lib/disdex/shared/crypto-daily-risk.json")
PRIOR_DIGEST = "259195475f758dac62205723225bd7b381e541e643784cdef9282aa7e215aa63"
COUNTS = {**q102.COUNTS, "ordersEnabled": False}


def expected_plan(payload):
    return {"schema": "disdex-q102-shared-stop-observation/v1", "ownerGoalId": GOAL,
            "deploymentTarget": gate.DEPLOYMENT_TARGET, "writerSha": WRITER_SHA, "q102Sha": q102.Q102_SHA,
            "predecessorModuleSha256": PRIOR_DIGEST, "observationSha256": gate.sha256(payload),
            "preserveGlobalHold": True, "preserveExistingStops": True, **COUNTS}


def immutable_sha(path, digest):
    meta, _ = read_known_file(path, 0)
    gate.require(meta is not None and meta["sha256"] == digest, "Q102_OBSERVER_PREDECESSOR_CHANGED")


def authorize(args, digest):
    rows = json.loads(read_known_file(q102.APPROVALS, 1000)[1])
    found = [row for row in rows if row.get("id") == GOAL]
    gate.require(len(found) == 1, "Q102_OBSERVER_OWNER_GOAL_UNAVAILABLE")
    row = found[0]
    goal, claim, now = row.get("goal") or {}, row.get("goalActiveClaim") or {}, boot.now()
    gate.require(row.get("status") == "DISPATCHED" and row.get("requestActor") == gate.OWNER
                 and goal.get("fingerprint") == FINGERPRINT and goal.get("operation") == OPERATION
                 and goal.get("scope") == SCOPE and goal.get("ordersEnabled") is False
                 and claim.get("candidateSha") == args.candidate and claim.get("ciRunId") == args.ci
                 and claim.get("runId") == args.run and claim.get("planSha256") == args.campaign
                 and claim.get("ordersEnabled") is False and type(claim.get("claimedAt")) is int
                 and 0 <= now - claim["claimedAt"] <= 300_000, "Q102_OBSERVER_OWNER_CLAIM_MISMATCH")
    gate.root_immutable(PUBLIC_KEY)
    token = sys.stdin.readline(16386).strip()
    signed = verify(token, PUBLIC_KEY, gate.REPO, args.candidate, SCOPE, gate.OWNER, digest, orders_enabled=False)
    gate.require(signed["issuedAt"] >= claim["claimedAt"] // 1000, "Q102_OBSERVER_OWNER_TOKEN_STALE")
    verify(token, PUBLIC_KEY, gate.REPO, args.candidate, SCOPE, gate.OWNER, digest, orders_enabled=False,
           nonce_dir=NONCES)


def check_writer():
    rows = boot.sysctl("list-units", "--plain", "--no-legend", "--state=active,activating,reloading",
                       "disdex-shared-crypto-risk@*.service").splitlines()
    gate.require([line.split()[0] for line in rows if line.split()] == [WRITER], "Q102_OBSERVER_WRITER_NOT_UNIQUE")
    current = boot.run_state(WRITER)
    gate.require(current["ActiveState"] == "active" and current["SubState"] == "running"
                 and current["NeedDaemonReload"] == "no" and int(current["MainPID"]) > 0,
                 "Q102_OBSERVER_WRITER_NOT_READY")
    return int(current["MainPID"])


def runner_identities(config):
    return {row["scope"]: q102.scope_identity(boot.run_state(row["unit"])) for row in config["runners"]}


def check_snapshot(obs, proof, after):
    if not (obs.get("schema") == "resident-stop-observation/v1" and obs.get("ok") is True
            and obs.get("readOnly") is True and obs.get("runtimeSha") == WRITER_SHA
            and obs.get("ordersSent") == obs.get("cancelsSent") == 0
            and obs.get("ownerShaByStrategy", {}).get("Q102") == q102.Q102_SHA
            and type(obs.get("checkedAt")) is int and after <= obs["checkedAt"] <= boot.now()
            and obs.get("unprotectedCount") == 0 and len(obs.get("positions", [])) == 1):
        return False
    symbol, _, qty, _, client_id, order_id, price, _, _, status = proof
    row = obs["positions"][0]
    if not (row.get("symbol") == symbol and row.get("positionSide") == "SHORT"
            and row.get("strategy") == "Q102" and row.get("protected") is True
            and row.get("readBackStatus") == "VERIFIED" and q102.number(row.get("quantity")) == qty
            and len(row.get("orders", [])) == 1):
        return False
    order = row["orders"][0]
    return (order.get("clientOrderId") == client_id and str(order.get("orderId")) == order_id
            and order.get("side") == "BUY" and order.get("reduceOnly") is True and order.get("status") == status
            and q102.number(order.get("quantity")) == qty and q102.number(order.get("stopPrice")) == price)


def wait_projection(config, pid, started, proof, payload):
    mounted = Path("/proc") / str(pid) / "root" / MODULE.relative_to("/")
    gate.require(mounted.read_bytes() == payload, "Q102_OBSERVER_OVERLAY_NOT_EFFECTIVE")
    deadline = time.monotonic() + 95
    while time.monotonic() < deadline:
        gate.require(check_writer() == pid, "Q102_OBSERVER_WRITER_RESTARTED")
        obs = boot.read_obj(OBS)
        risk = boot.read_obj(RISK)
        if risk["updatedAt"] >= started and check_snapshot(obs, proof, started):
            boot.verify_shared(config)
            return obs["checkedAt"]
        time.sleep(3)
    raise RuntimeError("Q102_OBSERVER_PROJECTION_NOT_VERIFIED")


def run(args, config, payload, digest):
    immutable_sha(MODULE, PRIOR_DIGEST)
    immutable_sha(BASE_UNIT, "823c0fdde68d0b354b8e6794ea81e916dd70be4944829d2348e30203f42db429")
    immutable_sha(CERTIFIED, "394ca0095671d4d94a9da4bada3597b4ad25b356a955f3575ba295f364702d6d")
    gate.require(set(boot.sysctl("show", WRITER, "-p", "DropInPaths", "--value").split()) == {str(CERTIFIED)}
                 and not DROPIN.exists() and not DROPIN.is_symlink(), "Q102_OBSERVER_WRITER_OVERRIDE_PRESENT")
    old_pid = check_writer()
    peers = runner_identities(config)
    gate.require(peers[q102.Q102][:2] == ("active", "running"), "Q102_OBSERVER_PEER_NOT_READY")
    with account_lease(q102.V4_SHA, args.run) as book:
        try:
            before, _ = q102.account_proof(book, config)
        finally:
            book.release()
    if args.mode == "preflight":
        return {"status": "Q102_OBSERVER_PREFLIGHT_PASS", "signedPositions": 1, "signedStops": 1, **COUNTS}
    authorize(args, digest)
    ARTIFACTS.mkdir(mode=0o755, exist_ok=True)
    gate.trusted_dir(ARTIFACTS, 0o755)
    stage = ARTIFACTS / args.run
    stage.mkdir(mode=0o755)
    gate.trusted_dir(stage, 0o755)
    source, checksums = stage / "observation.ts", stage / "sha256sums"
    gate.install_exact(source, payload)
    gate.install_exact(checksums, f"{gate.sha256(payload)}  {source}\n".encode())
    binding = (f"[Service]\nBindReadOnlyPaths={source}:{MODULE}\n"
               f"ExecStartPre=/usr/bin/sha256sum --status --check {checksums}\n").encode()
    gate.require(check_writer() == old_pid and runner_identities(config) == peers, "Q102_OBSERVER_RUNTIME_CHANGED")
    boot.verify_shared(config)
    gate.install_exact(DROPIN, binding)
    try:
        boot.sysctl("daemon-reload")
        started = boot.now()
        boot.sysctl("restart", WRITER)
        pid = check_writer()
        gate.require(pid != old_pid, "Q102_OBSERVER_WRITER_NOT_RELOADED")
        checked_at = wait_projection(config, pid, started, before, payload)
        with account_lease(q102.V4_SHA, args.run) as book:
            try:
                after, _ = q102.account_proof(book, config)
                gate.require(before == after and runner_identities(config) == peers
                             and check_snapshot(boot.read_obj(OBS), after, checked_at),
                             "Q102_OBSERVER_SIGNED_COMPARISON_CHANGED")
            finally:
                book.release()
        return {"status": "Q102_OBSERVER_VERIFIED", "writerPidBefore": old_pid, "writerPidAfter": pid,
                "observedAt": checked_at, "signedPositions": 1, "signedStops": 1, "unprotectedCount": 0, **COUNTS}
    except BaseException:
        gate.require(DROPIN.read_bytes() == binding, "Q102_OBSERVER_ROLLBACK_OVERRIDE_CHANGED")
        DROPIN.unlink()
        boot.sysctl("daemon-reload")
        boot.sysctl("restart", WRITER)
        check_writer()
        raise


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=("preflight", "apply"), required=True)
    for field in ("candidate", "run", "ci", "campaign"):
        parser.add_argument("--" + field, required=True)
    args = parser.parse_args()
    gate.require(os.geteuid() == 0 and gate.SHA_RE.fullmatch(args.candidate) and gate.RUN_ID_RE.fullmatch(args.run)
                 and gate.RUN_ID_RE.fullmatch(args.ci) and gate.SHA256_RE.fullmatch(args.campaign),
                 "Q102_OBSERVER_ARGUMENTS_INVALID")
    root = Path(__file__).resolve().parent
    gate.trusted_dir(root, 0o700)
    for filename in ("plan.json", "observation.ts"):
        gate.root_immutable(root / filename, mode=0o400)
    plan, module = (root / "plan.json").read_bytes(), (root / "observation.ts").read_bytes()
    gate.require(json.loads(plan) == expected_plan(module), "Q102_OBSERVER_PLAN_CHANGED")
    with os.fdopen(os.open(boot.OPS / "deployment-execution.lock", os.O_RDONLY | os.O_NOFOLLOW), "rb") as lock:
        acquire_deployment_lock(lock.fileno())
        config = boot.load_plan(q102.BOOT)
        boot.verify_shared(config)
        print(json.dumps(run(args, config, module, gate.sha256(plan)), sort_keys=True), flush=True)


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        tag = str(error).split(":", 1)[0]
        print(tag if re.fullmatch("[A-Z][A-Z0-9_]{3,110}", tag) else type(error).__name__, file=sys.stderr)
        sys.exit(1)

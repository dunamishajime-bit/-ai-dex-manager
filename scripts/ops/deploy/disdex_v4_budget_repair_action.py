"""Protected transport for the exact V4 budget repair."""
import json
import os
from pathlib import Path
import re
import selectors
import shlex
import subprocess
import sys
import tempfile
import time
from urllib.error import HTTPError

from disdex_aster_capacity_joint_approval import BUNDLE_GOAL, CHARTERS
from disdex_aster_capacity_root_action import bridge_failure_reason
from disdex_v4_budget_repair_live import COUNTERS, SOURCE, V4_IDLE_STALE_RECOVERY, transition_from_plan
import disdex_v4_scoped_renewal as renewal
from disdex_v4_scoped_certification_action import HOST, REPO, api_json, check, hash_bytes, private_write, read_regular, require, verify_runtime_ci


EXECUTOR = "disdex_v4_budget_repair_live.py"
ROOT_PLAN = Path("docs/implementation/v4-budget-repair-live")
ACTIVE_ROOT_PLAN = Path("docs/implementation/v4-active-lock-cutover")
RECEIPTS = {"preflight": "V4_REPAIR_PREFLIGHT_PASS", "execute": "V4_REPAIR_COMMITTED", **renewal.RECEIPTS}
PUBLISH_ORDERS = {"execute", "renew-permit"}
IDLE_REVIEW_EVENT = "V4_IDLE_FALSE_OWNERSHIP_REVIEW_RECONCILED"


def claim_with_verified_retry(bridge, request, charter, *, already_claimed, pause=time.sleep):
    # The first signature can wait for GitHub before Root starts. A live Root
    # session already waiting for its second signature keeps the shorter bound.
    delays = (2,) if already_claimed else (2, 12, 30)
    for delay in (*delays, None):
        try:
            return bridge("claim_goal_release", **request)
        except ValueError as error:
            if delay is None or str(error) != "V4_REPAIR_BRIDGE_GOAL_GITHUB_ATTESTATION_UNAVAILABLE":
                raise
            current = bridge("get_goal_status")["approval"]
            claim = current.get("goalActiveClaim")
            if already_claimed:
                expected = {"runId": request["run_id"], "candidateSha": request["target_sha"],
                            "ciRunId": request["ci_run_id"], "planSha256": request["plan_sha256"],
                            "ordersEnabled": request["orders_enabled"]}
                valid = current.get("status") == "DISPATCHED" and isinstance(claim, dict) and all(
                    claim.get(key) == value for key, value in expected.items())
            else:
                valid = current.get("status") == "APPROVED" and not claim
            require(valid and current.get("goal") == charter, "V4_REPAIR_OWNER_GOAL_CHANGED_DURING_ATTESTATION")
            pause(delay)


def run_root(argv, mode, sign, *, source=SOURCE):
    record = None
    initial_token = sign() if mode == "execute" else None
    with subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0) as process:
        try:
            if initial_token is not None:
                process.stdin.write(initial_token.encode("ascii") + b"\n")
            pending = b""
            renewed = False
            idle_review_seen = False
            deadline = time.monotonic() + 1120
            with selectors.DefaultSelector() as selector:
                selector.register(process.stdout, selectors.EVENT_READ)
                while time.monotonic() < deadline:
                    if not selector.select(4):
                        continue
                    part = os.read(process.stdout.fileno(), 16384)
                    if not part:
                        break
                    pending += part
                    require(len(pending) < 65536, "V4_REPAIR_RESPONSE_TOO_LARGE")
                    while b"\n" in pending:
                        line, pending = pending.split(b"\n", 1)
                        received = json.loads(line)
                        require(isinstance(received, dict), "V4_REPAIR_RESPONSE_INVALID")
                        status = received["status"]
                        if status == IDLE_REVIEW_EVENT:
                            require(mode == "execute" and source == V4_IDLE_STALE_RECOVERY and not renewed
                                    and record is None and not idle_review_seen
                                    and received.keys() == {"status", *COUNTERS}
                                    and all(type(received[key]) is int and received[key] == 0 for key in COUNTERS),
                                    "V4_REPAIR_IDLE_REVIEW_RESPONSE_INVALID")
                            idle_review_seen = True
                            print(json.dumps(received, sort_keys=True), flush=True)
                            continue
                        require(status in {*RECEIPTS.values(), "V4_REPAIR_READY_FOR_FRESH_SIGNATURE",
                                           "V4_RENEW_READY_FOR_SIGNATURE", "V4_RENEW_NOT_DUE",
                                           "V4_REPAIR_ROLLED_BACK"}, "V4_REPAIR_RESPONSE_INVALID")
                        print(json.dumps(received, sort_keys=True), flush=True)
                        if status == "V4_REPAIR_READY_FOR_FRESH_SIGNATURE":
                            require(mode == "execute" and not renewed and record is None,
                                    "V4_REPAIR_SIGNATURE_SEQUENCE_INVALID")
                            process.stdin.write(sign().encode("ascii") + b"\n")
                            renewed = True
                        elif status == "V4_RENEW_READY_FOR_SIGNATURE":
                            require(mode in renewal.MODES and not renewed and record is None
                                    and received.get("operation") == mode and received.get("sourceSha") == source,
                                    "V4_RENEW_SIGNATURE_SEQUENCE_INVALID")
                            process.stdin.write(sign().encode("ascii") + b"\n")
                            renewed = True
                        elif status == RECEIPTS[mode] or (status == "V4_RENEW_NOT_DUE" and mode in renewal.MODES):
                            require(record is None, "V4_REPAIR_DUPLICATE_RECEIPT")
                            record = received
            result = process.wait(timeout=15)
            not_due = isinstance(record, dict) and record.get("status") == "V4_RENEW_NOT_DUE"
            require(result == 0 and not pending and isinstance(record, dict)
                    and record.get("sourceSha") == source
                    and record.get("ordersEnabled") is (mode in PUBLISH_ORDERS and not not_due)
                    and all(type(record.get(key)) is int and record[key] == 0 for key in COUNTERS),
                    "V4_REPAIR_ROOT_TRANSACTION_FAILED")
            if mode == "execute":
                cycles = record.get("cycles") or []
                require(renewed and len(cycles) >= 3 and cycles == sorted(set(cycles))
                        and type(record.get("pid")) is int and record["pid"] > 0,
                        "V4_REPAIR_PROCESSING_RECEIPT_INVALID")
            if mode in renewal.MODES:
                require(record.get("operation") == mode and renewed != not_due
                        and (not_due or (type(record.get("previousExpiresAt")) is int
                                         and type(record.get("expiresAt")) is int
                                         and record["expiresAt"] > record["previousExpiresAt"]
                                         and type(record.get("pid")) is int and record["pid"] > 0)),
                        "V4_RENEW_RECEIPT_INVALID")
            return record
        finally:
            if process.poll() is None:
                # Closing stdin rejects an outstanding signature before the
                # SSH session exits. Root retains its sealed rollback packet.
                process.stdin.close()
                try:
                    process.wait(timeout=120)
                except subprocess.TimeoutExpired:
                    process.terminate()
                    process.wait(timeout=15)


def execute(env):
    require((env["GITHUB_REPOSITORY"], env["GITHUB_REF"], env["GITHUB_ACTOR"], env["GITHUB_EVENT_NAME"])
            == (REPO, "refs/heads/master", "dunamishajime-bit", "workflow_dispatch"),
            "V4_REPAIR_PROTECTED_ENVIRONMENT_REQUIRED")
    candidate = check(env["V4_REPAIR_CANDIDATE"], r"[a-f0-9]{40}", "V4_REPAIR_CANDIDATE_INVALID")
    run = check(env["GITHUB_RUN_ID"], r"[0-9]{1,20}", "V4_REPAIR_RUN_INVALID")
    ci = check(env["V4_REPAIR_CI"], r"[0-9]{1,20}", "V4_REPAIR_CI_INVALID")
    runtime_ci = check(env["V4_REPAIR_RUNTIME_CI"], r"[0-9]{1,20}", "V4_REPAIR_CI_INVALID")
    root_mode = check(env["V4_REPAIR_MODE"], r"preflight|execute|preflight-active|execute-active|renew-preflight|renew-permit|renew-evidence",
                      "V4_REPAIR_MODE_INVALID")
    active = root_mode.endswith("-active")
    mode = root_mode.removesuffix("-active") if active else root_mode
    renewing = mode in renewal.RECEIPTS
    plan_root = renewal.PLAN_ROOT if renewing else ACTIVE_ROOT_PLAN if active else ROOT_PLAN
    executor = renewal.EXECUTOR if renewing else EXECUTOR
    identifier = [] if renewing else [check(env["V4_REPAIR_PROOF"], r"[a-f0-9]{32}", "V4_REPAIR_PROOF_INVALID")]
    auth = env["GITHUB_TOKEN"]
    checkout = Path.cwd() / "owner-plan-candidate"
    require(subprocess.check_output(["git", "rev-parse", "HEAD"], text=True, cwd=checkout).strip() == candidate,
            "V4_REPAIR_CONTROL_SHA_MISMATCH")
    raw = read_regular(checkout / plan_root / "plan.json")
    plan = json.loads(raw)
    if renewing:
        source = renewal.SOURCE
    else:
        source = transition_from_plan(plan, active=active).source
    files = [checkout / plan_root / "plan.json"]
    if not renewing:
        files.append(checkout / plan_root / "bundle-plan.json")
    campaign_bytes = read_regular(checkout / "docs/implementation/goal-campaigns" / (BUNDLE_GOAL + ".json"))
    campaign, charter = json.loads(campaign_bytes), CHARTERS[BUNDLE_GOAL]
    plan_digest, campaign_digest = hash_bytes(raw), hash_bytes(campaign_bytes)
    orders = plan.get("ordersEnabled") if renewing else True
    require(type(orders) is bool and campaign.get("ordersEnabled") is orders
            and all(campaign.get(k) == charter[k] for k in ("kind", "scope", "subject", "operation"))
            and campaign.get("runtimeSourceSha") == source and campaign.get("goalFingerprint") == charter["fingerprint"]
            and campaign.get("executionPlanSha256") == plan_digest,
            "V4_REPAIR_CAMPAIGN_MISMATCH")
    if renewing:
        require(plan.get("operation") in renewal.MODES and (mode == "renew-preflight" or plan["operation"] == mode)
                and orders is (plan["operation"] == "renew-permit"), "V4_RENEW_PLAN_MODE_MISMATCH")
    else:
        require(hash_bytes(read_regular(files[-1])) == plan["bundlePlanSha256"], "V4_REPAIR_BUNDLE_MISMATCH")
    verify_runtime_ci(auth, ci, candidate)
    verify_runtime_ci(auth, runtime_ci, source)
    require(executor in plan["executorsSha256"] and len(plan["executorsSha256"]) <= 40,
            "V4_REPAIR_EXECUTOR_MANIFEST_INVALID")
    deploy = Path.cwd() / "scripts/ops/deploy"

    def bridge(action, **body):
        try:
            value = api_json(f"https://{HOST}/api/system/deploy-approval", env["DISDEX_OWNER_BRIDGE"],
                             {"action": action, "goal_id": BUNDLE_GOAL, **body})
        except HTTPError as error:
            reason = bridge_failure_reason(error).removeprefix("CAPACITY_")
            raise ValueError("V4_REPAIR_" + reason) from None
        require(value.get("ok") is True, "V4_REPAIR_OWNER_BRIDGE_FAILED")
        return value

    approved = bridge("get_goal_status")["approval"]
    require(approved.get("status") == "APPROVED" and not approved.get("goalActiveClaim")
            and approved.get("goal") == charter, "V4_REPAIR_OWNER_GOAL_NOT_READY")
    claimed = False

    def sign():
        nonlocal claimed
        try:
            request = {"ci_run_id": ci, "target_sha": candidate, "plan_sha256": campaign_digest,
                       "execution_plan_sha256": plan_digest, "run_id": run, "orders_enabled": orders}
            result = claim_with_verified_retry(bridge, request, charter, already_claimed=claimed)
            claimed = True
        except Exception:
            active = bridge("get_goal_status")["approval"].get("goalActiveClaim") or {}
            claimed = active.get("runId") == run
            raise
        require(result.get("candidateSha") == candidate and result.get("signedPlanSha256") == plan_digest
                and result.get("runId") == run and result.get("ordersEnabled") is orders,
                "V4_REPAIR_OWNER_SIGNATURE_IDENTITY_MISMATCH")
        return check(result.get("token"), r"[A-Za-z0-9+/]{1,16382}={0,2}", "V4_REPAIR_OWNER_TOKEN_INVALID")

    with tempfile.TemporaryDirectory(prefix="disdex-v4-repair-") as temporary:
        work = Path(temporary)
        private_write(work / "key", env["DISDEX_VPS_KEY"])
        private_write(work / "hosts", env["DISDEX_VPS_KNOWN_HOSTS"])
        port = check(env.get("DISDEX_VPS_PORT") or "22", r"[0-9]{1,5}", "V4_REPAIR_SSH_PORT_INVALID")
        require(0 < int(port) < 65536 and env["DISDEX_VPS_HOST"] == HOST, "V4_REPAIR_HOST_MISMATCH")
        options = ["-i", str(work / "key"), "-o", "IdentitiesOnly=yes", "-o", "BatchMode=yes",
                   "-o", "StrictHostKeyChecking=yes", "-o", "UserKnownHostsFile=" + str(work / "hosts"),
                   "-o", "ConnectTimeout=12"]
        destination = "root@" + HOST
        ssh = ["ssh", "-T", "-p", port, *options, destination]
        for name, digest in plan["executorsSha256"].items():
            check(name, r"disdex_[a-z0-9_]+\.py", "V4_REPAIR_EXECUTOR_FILENAME_INVALID")
            require(hash_bytes(read_regular(deploy / name)) == digest, "V4_REPAIR_EXECUTOR_CONTENT_CHANGED")
            files.append(deploy / name)
        stage = subprocess.check_output([*ssh, "mktemp -d /tmp/disdex-v4-repair.XXXXXXXX"], text=True).strip()
        check(stage, r"/tmp/disdex-v4-repair\.[A-Za-z0-9]{8}", "V4_REPAIR_ROOT_PATH_INVALID")
        remote_paths = [stage + "/" + file.name for file in files]
        done = False
        try:
            subprocess.run(["scp", "-q", "-P", port, *options, *map(str, files), destination + ":" + stage + "/"],
                           check=True, timeout=65)
            subprocess.run([*ssh, shlex.join(["chmod", "0400", *remote_paths])], check=True, timeout=30)
            run_root([*ssh, shlex.join(["python3", "-B", stage + "/" + executor,
                                      candidate, run, ci, campaign_digest, root_mode, *identifier])], mode, sign, source=source)
            done = True
        finally:
            if claimed:
                result = bridge("finish_goal_release", run_id=run, outcome="success" if done else "failure", final=False)
                require(result.get("status") == "APPROVED", "V4_REPAIR_OWNER_PURPOSE_NOT_RELEASED")
            if done:
                subprocess.run([*ssh, shlex.join(["rm", "-f", "--", *remote_paths])], check=True, timeout=30)
                subprocess.run([*ssh, shlex.join(["rmdir", "--", stage])], check=True, timeout=30)


if __name__ == "__main__":
    try:
        execute(os.environ)
    except Exception as exc:
        reason = str(exc)
        sys.exit(reason if re.fullmatch(r"[A-Z][A-Z_0-9]{3,125}", reason) else "V4_REPAIR_PROTECTED_ACTION_FAILED")

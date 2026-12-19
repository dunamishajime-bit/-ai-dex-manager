"""Protected transport for the LTC close and V4 runtime projection."""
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
from disdex_v4_budget_repair_live import COUNTERS
from disdex_v4_budget_repair_action import claim_with_verified_retry
import disdex_v4_ltc_recovery as protocol
from disdex_v4_ltc_recovery import SOURCE
from disdex_v4_scoped_certification_action import HOST, REPO, api_json, check, hash_bytes, private_write, read_regular, require, verify_runtime_ci


EXECUTOR = protocol.EXECUTOR
RECEIPTS = {protocol.PREFLIGHT_MODE: protocol.PREFLIGHT, protocol.MODE: protocol.STATUS}


def run_root(argv, mode, sign, *, source=SOURCE):
    record = None
    signed = False
    with subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0) as process:
        try:
            pending = b""
            deadline = time.monotonic() + 1200
            with selectors.DefaultSelector() as selector:
                selector.register(process.stdout, selectors.EVENT_READ)
                while time.monotonic() < deadline:
                    if not selector.select(4):
                        continue
                    part = os.read(process.stdout.fileno(), 16384)
                    if not part:
                        break
                    pending += part
                    require(len(pending) < 65536, "V4_LTC_RECOVERY_RESPONSE_TOO_LARGE")
                    while b"\n" in pending:
                        line, pending = pending.split(b"\n", 1)
                        received = json.loads(line)
                        require(isinstance(received, dict) and received.get("sourceSha") == source,
                                "V4_LTC_RECOVERY_RESPONSE_INVALID")
                        status = received["status"]
                        if status == protocol.READY:
                            require(mode == protocol.MODE and not signed and record is None,
                                    "V4_LTC_RECOVERY_SIGNATURE_SEQUENCE_INVALID")
                            process.stdin.write(sign().encode("ascii") + b"\n")
                            signed = True
                        else:
                            require(status == RECEIPTS[mode] and record is None,
                                    "V4_LTC_RECOVERY_RESPONSE_INVALID")
                            record = received
                        print(json.dumps(received, sort_keys=True), flush=True)
            result = process.wait(timeout=15)
            require(result == 0 and not pending and isinstance(record, dict)
                    and record.get("ordersEnabled") is signed is (mode == protocol.MODE)
                    and all(type(record.get(key)) is int and record[key] == 0 for key in COUNTERS),
                    "V4_LTC_RECOVERY_ROOT_TRANSACTION_FAILED")
            if signed:
                cycles = record["cycles"]
                require(len(cycles) == 3 and cycles == sorted(set(cycles)) and type(record["pid"]) is int
                        and record["pid"] > 0, "V4_LTC_RECOVERY_CYCLE_RECEIPT_INVALID")
            return record
        finally:
            if process.poll() is None:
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
    mode = env["V4_REPAIR_MODE"]
    require(mode in RECEIPTS, "V4_LTC_RECOVERY_MODE_INVALID")
    source = protocol.SOURCE
    auth = env["GITHUB_TOKEN"]
    checkout = Path.cwd() / "owner-plan-candidate"
    require(subprocess.check_output(["git", "rev-parse", "HEAD"], text=True, cwd=checkout).strip() == candidate,
            "V4_LTC_RECOVERY_CONTROL_SHA_MISMATCH")
    plan_path = checkout / protocol.PLAN_ROOT / "plan.json"
    raw = read_regular(plan_path)
    plan = json.loads(raw)
    files = [plan_path]
    campaign_bytes = read_regular(checkout / "docs/implementation/goal-campaigns" / (BUNDLE_GOAL + ".json"))
    campaign, charter = json.loads(campaign_bytes), CHARTERS[BUNDLE_GOAL]
    plan_digest, campaign_digest = hash_bytes(raw), hash_bytes(campaign_bytes)
    orders = True
    require(campaign.get("ordersEnabled") is True and plan.get("ordersEnabled") is True
            and plan.get("operation") == protocol.MODE and plan.get("sourceSha") == source
            and all(campaign.get(k) == charter[k] for k in ("kind", "scope", "subject", "operation"))
            and campaign.get("runtimeSourceSha") == source and campaign.get("goalFingerprint") == charter["fingerprint"]
            and campaign.get("executionPlanSha256") == plan_digest,
            "V4_LTC_RECOVERY_CAMPAIGN_MISMATCH")
    verify_runtime_ci(auth, ci, candidate)
    verify_runtime_ci(auth, runtime_ci, source)
    patch = Path.cwd() / "protocol-patch"
    patch_sha = check(plan["patchSourceSha"], r"[a-f0-9]{40}", "V4_LTC_RECOVERY_PATCH_SHA_INVALID")
    patch_ci = check(env["V4_LTC_PATCH_CI"], r"[0-9]{1,20}", "V4_LTC_PATCH_CI_INVALID")
    verify_runtime_ci(auth, patch_ci, patch_sha)
    require(subprocess.check_output(["git", "rev-parse", "HEAD"], text=True, cwd=patch).strip() == patch_sha,
            "V4_LTC_RECOVERY_PATCH_SHA_MISMATCH")
    for name, relative in protocol.PAYLOADS.items():
        payload = patch / relative
        require(payload.name == name and hash_bytes(read_regular(payload)) == plan["filesSha256"][name],
                "V4_LTC_PATCH_PAYLOAD_CHANGED")
        files.append(payload)
    require(EXECUTOR in plan["executorsSha256"] and len(plan["executorsSha256"]) <= 40,
            "V4_LTC_RECOVERY_EXECUTOR_MANIFEST_INVALID")
    deploy = Path.cwd() / "scripts/ops/deploy"
    witness = deploy / protocol.WITNESS
    require(hash_bytes(read_regular(witness)) == plan["witnessSha256"], "V4_LTC_WITNESS_CHANGED")
    files.append(witness)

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
            result = claim_with_verified_retry(bridge, request, charter, already_claimed=False)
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
            run_root([*ssh, shlex.join(["python3", "-B", stage + "/" + EXECUTOR,
                                      candidate, run, ci, campaign_digest, mode])], mode, sign, source=source)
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

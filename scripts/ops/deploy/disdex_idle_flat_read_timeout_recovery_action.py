"""Protected GitHub Actions transport for exact IDLE maintenance."""
import base64
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tempfile
from urllib.error import HTTPError, URLError

from disdex_idle_flat_read_timeout_recovery import CURRENT_FETCH_INCIDENT_AT, STAGING, load_plan
from disdex_q102_flat_pending_recovery_action import GOAL, STAGE
from disdex_v4_scoped_certification_action import (
    HOST, REPO, api_json, check, hash_bytes, is_monitor_binding_goal, private_write,
    read_regular, require, verify_runtime_ci,
)

ROOT_FILES = ("disdex_idle_flat_read_timeout_recovery.py", "disdex_runner_scoped_order_enable.py",
              "disdex_stable4_dd30_monitor_cutover.py", "disdex_v4_companion_dd.py",
              "disdex_stable4_live_dd_prepare.py", "disdex_owner_approval.py", "disdex_deployment_contract.py",
              "disdex_stable4_pinned_boot_restore.py", "disdex_aster_capacity_account_lease.py",
              "disdex_aster_capacity_config_packet.py")


def safe_error(error):
    if isinstance(error, HTTPError):
        return f"IDLE_RECOVERY_HTTP_{error.code}"
    if isinstance(error, (TimeoutError, subprocess.TimeoutExpired)):
        return "IDLE_RECOVERY_TRANSPORT_TIMEOUT"
    if isinstance(error, URLError):
        return "IDLE_RECOVERY_NETWORK_FAILURE"
    if isinstance(error, subprocess.CalledProcessError):
        return f"IDLE_RECOVERY_SUBPROCESS_EXIT_{error.returncode}"
    message = str(error)
    return message if re.fullmatch(r"[A-Z][A-Z_0-9]{3,110}", message) else "IDLE_TIMEOUT_RECOVERY_ACTION_BLOCKED"


def main(env):
    require((env.get("GITHUB_REPOSITORY"), env.get("GITHUB_REF"), env.get("GITHUB_ACTOR"), env.get("GITHUB_EVENT_NAME"))
            == (REPO, "refs/heads/master", "dunamishajime-bit", "workflow_dispatch"), "PROTECTED_WORKFLOW_REQUIRED")
    candidate = check(env.get("IDLE_CANDIDATE_SHA"), r"[a-f0-9]{40}", "IDLE_RECOVERY_CANDIDATE_INVALID")
    ci = check(env.get("IDLE_CI_RUN_ID"), r"[0-9]{1,20}", "IDLE_RECOVERY_CI_INVALID")
    run = check(env.get("GITHUB_RUN_ID"), r"[0-9]{1,20}", "IDLE_RECOVERY_RUN_INVALID")
    attempt = check(env.get("GITHUB_RUN_ATTEMPT"), r"[0-9]{1,8}", "IDLE_RECOVERY_ATTEMPT_INVALID")
    mode = check(env.get("IDLE_MODE"), r"preflight|execute", "IDLE_RECOVERY_MODE_INVALID")
    port = check(env.get("DISDEX_VPS_PORT") or "22", r"[0-9]{1,5}", "IDLE_RECOVERY_PORT_INVALID")
    require(env.get("DISDEX_VPS_HOST") == HOST and 0 < int(port) < 65_536, "IDLE_RECOVERY_HOST_MISMATCH")
    data = Path.cwd() / "owner-plan-candidate"
    require(subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=data, text=True).strip() == candidate,
            "IDLE_RECOVERY_CONTROL_SHA_MISMATCH")
    plan_raw = read_regular(data / "docs/implementation/idle-flat-read-timeout-recovery/plan.json")
    plan = load_plan(plan_raw)
    if plan.get("incidentAt") == CURRENT_FETCH_INCIDENT_AT:
        current = Path(__file__).parent
        candidate_deploy = data / "scripts/ops/deploy"
        for file in (*ROOT_FILES, Path(__file__).name):
            require(read_regular(current / file) == read_regular(candidate_deploy / file),
                    "IDLE_CURRENT_RECOVERY_EXECUTORS_CHANGED")
    goal_raw = read_regular(data / "docs/implementation/goal-campaigns" / (GOAL + ".json"))
    goal = json.loads(goal_raw)
    plan_hash = hash_bytes(plan_raw)
    require(is_monitor_binding_goal("bind-dd", goal) and goal.get("executionPlanSha256") == plan_hash
            and goal.get("runtimeSourceSha") == plan["runtimeSha"], "IDLE_RECOVERY_PURPOSE_MISMATCH")
    verify_runtime_ci(env["GITHUB_TOKEN"], ci, candidate)
    print("IDLE_RECOVERY_EXACT_CANDIDATE_VERIFIED", flush=True)

    def bridge(action, **body):
        result = api_json(f"https://{HOST}/api/system/deploy-approval", env["DISDEX_OWNER_BRIDGE"],
                          {"action": action, "goal_id": GOAL, **body})
        require(result.get("ok") is True, "IDLE_RECOVERY_OWNER_BRIDGE_FAILED")
        return result

    record = bridge("get_goal_status")["approval"]
    require(record.get("status") == "APPROVED" and not record.get("goalActiveClaim")
            and is_monitor_binding_goal("bind-dd", record.get("goal", {})), "IDLE_RECOVERY_OWNER_GOAL_NOT_READY")
    print("IDLE_RECOVERY_OWNER_GOAL_READY", flush=True)
    ident = hash_bytes(f"idle-timeout:{run}:{attempt}".encode())[:32]
    packet = str(STAGING / ident)
    with tempfile.TemporaryDirectory(prefix="idle-recovery-") as folder:
        work = Path(folder)
        private_write(work / "key", env["DISDEX_VPS_KEY"])
        private_write(work / "known_hosts", env["DISDEX_VPS_KNOWN_HOSTS"])
        ssh = ["ssh", "-T", "-i", str(work / "key"), "-o", "BatchMode=yes", "-o", "IdentitiesOnly=yes",
               "-o", "StrictHostKeyChecking=yes", "-o", "UserKnownHostsFile=" + str(work / "known_hosts"),
               "-o", "ConnectTimeout=12", "-p", port, "root@" + HOST]

        def remote(args, data=None, timeout=45, capture=False):
            return subprocess.run(ssh + [shlex.join(args)], input=data, check=True, timeout=timeout,
                                  stdout=subprocess.PIPE if capture else None)

        payload = {name: Path(__file__).with_name(name).read_bytes() for name in ROOT_FILES}
        payload["plan.json"] = plan_raw
        remote(["python3", "-c", STAGE, packet],
               json.dumps({name: base64.b64encode(raw).decode("ascii") for name, raw in payload.items()}).encode())
        print("IDLE_RECOVERY_ROOT_PACKET_STAGED", flush=True)
        claimed = succeeded = False
        try:
            try:
                claim = bridge("claim_goal_release", ci_run_id=ci, target_sha=candidate,
                               plan_sha256=hash_bytes(goal_raw), execution_plan_sha256=plan_hash,
                               run_id=run, orders_enabled=False)
                claimed = True
            except Exception:
                active = bridge("get_goal_status")["approval"].get("goalActiveClaim") or {}
                claimed = active.get("runId") == run
                raise
            require(claim.get("candidateSha") == candidate and claim.get("signedPlanSha256") == plan_hash
                    and claim.get("runId") == run and claim.get("ordersEnabled") is False, "IDLE_RECOVERY_CLAIM_MISMATCH")
            print("IDLE_RECOVERY_EXACT_OWNER_CLAIM_ACTIVE", flush=True)
            token = check(claim.get("token"), r"[A-Za-z0-9+/]{1,16382}={0,2}", "IDLE_RECOVERY_TOKEN_INVALID")
            result = json.loads(remote(["python3", "-B", packet + "/" + ROOT_FILES[0], ident, candidate, mode, run],
                                       token.encode("ascii"), timeout=335, capture=True).stdout)
            expected = "IDLE_FLAT_TIMEOUT_REPAIRED" if mode == "execute" else "IDLE_FLAT_TIMEOUT_PREFLIGHT_PASS"
            require(result.get("status") == expected and result.get("sourceSha") == plan["runtimeSha"]
                    and result.get("ordersEnabled") is False and result.get("existingAuthorityPreserved") is True
                    and all(type(result.get(key)) is int and result[key] == 0
                            for key in ("ordersSent", "cancelsSent", "positionChangesSent")), "IDLE_RECOVERY_RECEIPT_INVALID")
            print(json.dumps(result, sort_keys=True), flush=True)
            succeeded = True
        finally:
            try:
                remote(["/usr/bin/rm", "-f", "--", *(packet + "/" + name for name in payload)])
                remote(["/usr/bin/rmdir", "--", packet])
            finally:
                if claimed:
                    result = bridge("finish_goal_release", run_id=run,
                                    outcome="success" if succeeded else "failure", final=False)
                    require(result.get("status") == "APPROVED", "IDLE_RECOVERY_OWNER_GOAL_NOT_RELEASED")


if __name__ == "__main__":
    try:
        main(os.environ)
    except Exception as error:
        sys.exit(safe_error(error))

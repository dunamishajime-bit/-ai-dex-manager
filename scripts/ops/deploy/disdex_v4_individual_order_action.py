"""Transport the signed one-Runner V4 activation plan to the protected Root gate."""
import base64
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tempfile

from disdex_q102_flat_pending_recovery_action import STAGE
from disdex_v4_individual_order_commit import COUNTERS, GOAL, OPERATION, RUNTIME, RUNNER, TRANSACTIONS
from disdex_v4_scoped_certification_action import (
    HOST, REPO, api_json, check, hash_bytes, private_write, read_regular, require, verify_runtime_ci,
)

ROOT_FILES = ("disdex_v4_individual_order_commit.py", "disdex_runner_scoped_order_enable.py",
              "disdex_stable4_dd30_monitor_cutover.py", "disdex_v4_scoped_refresh_schedule.py",
              "disdex_v4_companion_dd.py", "disdex_stable4_live_dd_prepare.py",
              "disdex_owner_approval.py", "disdex_deployment_contract.py")
WORKFLOW = ".github/workflows/disdex-v4-individual-order-commit.yml"


def verify_cancelled_run(token, run_id):
    root = f"https://api.github.com/repos/{REPO}"
    run = api_json(f"{root}/actions/runs/{run_id}", token)
    require(str(run.get("id")) == run_id and run.get("path") == WORKFLOW
            and run.get("repository", {}).get("full_name") == REPO
            and run.get("actor", {}).get("login") == "dunamishajime-bit"
            and run.get("head_branch") == "master" and run.get("event") == "workflow_dispatch"
            and run.get("status") == "completed" and run.get("conclusion") == "cancelled",
            "V4_ORDER_PREVIOUS_RUN_NOT_CANCELLED")


def execute(env):
    require((env.get("GITHUB_REPOSITORY"), env.get("GITHUB_REF"), env.get("GITHUB_ACTOR"), env.get("GITHUB_EVENT_NAME"))
            == (REPO, "refs/heads/master", "dunamishajime-bit", "workflow_dispatch"), "PROTECTED_WORKFLOW_REQUIRED")
    candidate = check(env.get("V4_ORDER_CANDIDATE_SHA"), r"[a-f0-9]{40}", "V4_ORDER_CONTROL_SHA_INVALID")
    ci = check(env.get("V4_ORDER_CI_RUN_ID"), r"[0-9]{1,20}", "V4_ORDER_CI_INVALID")
    runtime_ci = check(env.get("V4_ORDER_RUNTIME_CI_RUN_ID"), r"[0-9]{1,20}", "V4_ORDER_RUNTIME_CI_INVALID")
    run = check(env.get("GITHUB_RUN_ID"), r"[0-9]{1,20}", "V4_ORDER_RUN_ID_INVALID")
    attempt = check(env.get("GITHUB_RUN_ATTEMPT"), r"[0-9]{1,8}", "V4_ORDER_ATTEMPT_INVALID")
    mode = check(env.get("V4_ORDER_MODE"), r"preflight|reconcile|recover-lease|execute|warmup|commit", "V4_ORDER_MODE_INVALID")
    cancelled_run = env.get("V4_ORDER_CANCELLED_RUN_ID") or ""
    if mode == "reconcile":
        check(cancelled_run, r"[0-9]{1,20}", "V4_ORDER_CANCELLED_RUN_ID_INVALID")
        require(cancelled_run != run, "V4_ORDER_CANCELLED_RUN_ID_INVALID")
        verify_cancelled_run(env["GITHUB_TOKEN"], cancelled_run)
    else:
        require(not cancelled_run, "V4_ORDER_CANCELLED_RUN_ID_UNEXPECTED")
    port = check(env.get("DISDEX_VPS_PORT") or "22", r"[0-9]{1,5}", "V4_ORDER_PORT_INVALID")
    require(0 < int(port) < 65536 and env.get("DISDEX_VPS_HOST") == HOST, "VPS_IDENTITY_MISMATCH")
    checkout = Path.cwd() / "owner-plan-candidate"
    head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=checkout, text=True).strip()
    require(head == candidate, "V4_ORDER_CANDIDATE_MISMATCH")
    directory = checkout / "docs/implementation/v4-individual-order"
    proof = {name: read_regular(directory / name) for name in ("plan.json", "bundle-plan.json")}
    campaign = read_regular(checkout / "docs/implementation/goal-campaigns" / (GOAL + ".json"))
    campaign_sha = hash_bytes(campaign)
    plan_sha = hash_bytes(proof["plan.json"])
    goal = json.loads(campaign)
    plan = json.loads(proof["plan.json"])
    require(goal.get("kind") == "RESTORE_RUNNER_LIVE" and goal.get("operation") == OPERATION
            and goal.get("scope") == goal.get("subject") == RUNNER and goal.get("ordersEnabled") is True
            and goal.get("runtimeSourceSha") == plan.get("sourceSha") == RUNTIME
            and goal.get("executionPlanSha256") == plan_sha and plan.get("ordersEnabled") is True,
            "V4_ORDER_CAMPAIGN_MISMATCH")
    verify_runtime_ci(env["GITHUB_TOKEN"], ci, candidate)
    verify_runtime_ci(env["GITHUB_TOKEN"], runtime_ci, RUNTIME)

    def bridge(action, **body):
        result = api_json(f"https://{HOST}/api/system/deploy-approval", env["DISDEX_OWNER_BRIDGE"],
                          {"action": action, "goal_id": GOAL, **body})
        require(result.get("ok") is True, "V4_ORDER_OWNER_BRIDGE_FAILED")
        return result

    approved = bridge("get_goal_status")["approval"]
    require(approved.get("goal", {}).get("fingerprint") == goal.get("goalFingerprint"), "V4_ORDER_OWNER_GOAL_MISMATCH")
    active = approved.get("goalActiveClaim") or {}
    if mode == "reconcile":
        require(approved.get("status") == "DISPATCHED" and active.get("runId") == cancelled_run,
                "V4_ORDER_CANCELLED_RUN_CLAIM_MISMATCH")
    else:
        require(approved.get("status") == "APPROVED" and not active, "V4_ORDER_OWNER_GOAL_NOT_READY")
    packet_id = hash_bytes(f"v4-individual:{run}:{attempt}".encode())[:32]
    stage = str(TRANSACTIONS / packet_id)
    with tempfile.TemporaryDirectory(prefix="v4-order-") as directory:
        work = Path(directory)
        private_write(work / "key", env["DISDEX_VPS_KEY"])
        private_write(work / "known_hosts", env["DISDEX_VPS_KNOWN_HOSTS"])
        ssh = ["ssh", "-T", "-i", str(work / "key"), "-o", "BatchMode=yes", "-o", "IdentitiesOnly=yes",
               "-o", "StrictHostKeyChecking=yes", "-o", "UserKnownHostsFile=" + str(work / "known_hosts"),
               "-o", "ConnectTimeout=12", "-p", port, "root@" + HOST]

        def remote(argv, data=None, timeout=45, capture=False):
            return subprocess.run(ssh + [shlex.join(argv)], input=data, check=True, timeout=timeout,
                                  stdout=subprocess.PIPE if capture else None)

        proof.update((name, Path(__file__).with_name(name).read_bytes()) for name in ROOT_FILES)
        remote(["python3", "-c", STAGE, stage], json.dumps({key: base64.b64encode(raw).decode()
                                                           for key, raw in proof.items()}).encode())
        claimed = finished = False
        try:
            if mode == "reconcile":
                response = remote(["python3", "-B", stage + "/" + ROOT_FILES[0], packet_id, candidate, campaign_sha,
                                   cancelled_run, "reconcile"], b"", timeout=45, capture=True)
                require(json.loads(response.stdout) == {"status": "V4_CANCELLED_WARMUP_ROLLED_BACK",
                        "sourceSha": RUNTIME, "ordersEnabled": False, **dict.fromkeys(COUNTERS, 0)},
                        "V4_ORDER_CANCELLED_RUN_ROOT_PROOF_INVALID")
                result = bridge("finish_goal_release", run_id=cancelled_run, outcome="failure", final=False)
                require(result.get("status") == "APPROVED", "V4_ORDER_OWNER_PURPOSE_NOT_RELEASED")
                print("V4_CANCELLED_WARMUP_CLAIM_RETURNED", flush=True)
                return
            token = ""
            if mode != "preflight":
                try:
                    approval = bridge("claim_goal_release", ci_run_id=ci, target_sha=candidate,
                                      plan_sha256=campaign_sha, execution_plan_sha256=plan_sha, run_id=run,
                                      orders_enabled=True)
                    claimed = True
                except Exception:
                    active = bridge("get_goal_status")["approval"].get("goalActiveClaim") or {}
                    claimed = active.get("runId") == run
                    raise
                require(approval.get("candidateSha") == candidate and approval.get("signedPlanSha256") == plan_sha
                        and approval.get("runId") == run and approval.get("ordersEnabled") is True,
                        "V4_ORDER_CLAIM_MISMATCH")
                token = check(approval.get("token"), r"[A-Za-z0-9+/]{1,16382}={0,2}", "V4_ORDER_TOKEN_INVALID")
            response = remote(["python3", "-B", stage + "/" + ROOT_FILES[0], packet_id, candidate, campaign_sha, run, mode],
                              token.encode("ascii"), timeout=1_150 if mode == "warmup" else 400, capture=True)
            receipt = json.loads(response.stdout)
            granting = mode in ("execute", "commit")
            expected = ("V4_INDIVIDUAL_ORDER_COMMITTED" if granting else
                        "V4_INDIVIDUAL_ORDER_WARMED_NO_AUTHORITY" if mode == "warmup" else
                        "V4_EXPIRED_LEASE_RECOVERED_NO_AUTHORITY" if mode == "recover-lease" else
                        "V4_INDIVIDUAL_ORDER_PREFLIGHT_PASS")
            print(json.dumps(receipt, sort_keys=True), flush=True)
            require(receipt.get("status") == expected and receipt.get("sourceSha") == RUNTIME
                    and receipt.get("ordersEnabled") is granting
                    and all(type(receipt.get(key)) is int and receipt[key] == 0 for key in COUNTERS),
                    "V4_ORDER_ROOT_RECEIPT_MISMATCH")
            finished = True
        finally:
            try:
                remote(["/usr/bin/rm", "-f", "--", *(stage + "/" + name for name in ROOT_FILES)])
            finally:
                if claimed:
                    complete = finished and mode in ("execute", "commit")
                    result = bridge("finish_goal_release", run_id=run, outcome="success" if finished else "failure",
                                    final=complete)
                    require(result.get("status") == ("COMPLETED" if complete else "APPROVED"),
                            "V4_ORDER_OWNER_PURPOSE_NOT_RELEASED")


if __name__ == "__main__":
    try:
        execute(os.environ)
    except Exception as error:
        reason = str(error)
        sys.exit(reason if re.fullmatch(r"[A-Z][A-Z_0-9:-]{3,160}", reason) else "V4_ORDER_ACTION_BLOCKED")

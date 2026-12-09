"""Protected transport for the P91 certificate-only Root publication."""
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import tempfile

from disdex_aster_capacity_joint_approval import BUNDLE_GOAL, CHARTERS
from disdex_v4_scoped_certification_action import (
    HOST, REPO, api_json, check, hash_bytes, private_write, read_regular, require, verify_runtime_ci,
)
from disdex_pengu_p91_certificate import CONTRACT, PLAN_SCHEMA, SCOPE, SOURCE


def verify_safety_ci(token, run):
    root = f"https://api.github.com/repos/{REPO}/actions/runs/{run}"
    value = api_json(root, token)
    require(value.get("head_sha") == SOURCE and value.get("status") == "completed"
            and value.get("conclusion") == "success" and value.get("repository", {}).get("full_name") == REPO,
            "P91_SAFETY_CI_NOT_EXACT")
    jobs = api_json(root + "/jobs", token).get("jobs") or []
    require(any(j["name"] == "source-and-safety" and j["conclusion"] == "success" for j in jobs),
            "P91_SAFETY_CI_NOT_PASSED")


def main():
    env = os.environ
    require(tuple(env.get(k) for k in ("GITHUB_REPOSITORY", "GITHUB_REF", "GITHUB_ACTOR", "GITHUB_EVENT_NAME"))
            == (REPO, "refs/heads/master", "dunamishajime-bit", "workflow_dispatch"),
            "P91_PROTECTED_WORKFLOW_REQUIRED")
    candidate = check(env.get("P91_CONTROL_SHA"), r"[0-9a-f]{40}", "P91_CONTROL_SHA_INVALID")
    ci = check(env.get("P91_CONTROL_CI"), r"[0-9]{1,20}", "P91_CONTROL_CI_INVALID")
    run = check(env.get("GITHUB_RUN_ID"), r"[0-9]{1,20}", "P91_RUN_ID_INVALID")
    mode = check(env.get("P91_MODE"), r"preflight|publish", "P91_MODE_INVALID")
    require(subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip() == candidate
            and env.get("P91_VPS_HOST") == HOST, "P91_CONTROL_OR_HOST_MISMATCH")
    checkout = Path.cwd()
    plan_path = checkout / "docs/implementation/pengu-p91-certificate/plan.json"
    charter_path = checkout / "docs/implementation/goal-campaigns" / (BUNDLE_GOAL + ".json")
    raw, charter_raw = read_regular(plan_path), read_regular(charter_path)
    plan, campaign = json.loads(raw), json.loads(charter_raw)
    plan_hash, campaign_hash = hash_bytes(raw), hash_bytes(charter_raw)
    charter = CHARTERS[BUNDLE_GOAL]
    require(plan["schema"] == PLAN_SCHEMA and plan["runtimeSourceSha"] == SOURCE and plan["scope"] == SCOPE
            and plan["contract"] == CONTRACT and plan["ordersEnabled"] is False
            and campaign["runtimeSourceSha"] == SOURCE and campaign["ordersEnabled"] is False
            and campaign["executionPlanSha256"] == plan_hash
            and all(campaign[k] == charter[k] for k in ("kind", "operation", "scope", "subject"))
            and campaign["goalFingerprint"] == charter["fingerprint"], "P91_EXACT_CAMPAIGN_REQUIRED")
    token = env["GITHUB_TOKEN"]
    verify_runtime_ci(token, ci, candidate)
    verify_runtime_ci(token, plan["runtimeCiRunId"], SOURCE)
    verify_safety_ci(token, plan["safetyCiRunId"])
    files = [plan_path]
    for name, digest in plan["executorsSha256"].items():
        require(re.fullmatch(r"disdex_[a-z0-9_]+\.py", name) is not None, "P91_EXECUTOR_NAME_INVALID")
        path = checkout / "scripts/ops/deploy" / name
        require(hash_bytes(read_regular(path)) == digest, "P91_EXECUTOR_HASH_CHANGED")
        files.append(path)

    def bridge(action, **body):
        result = api_json(f"https://{HOST}/api/system/deploy-approval", env["P91_OWNER_BRIDGE"],
                          {"action": action, "goal_id": BUNDLE_GOAL, **body})
        require(result.get("ok") is True, "P91_OWNER_BRIDGE_FAILED")
        return result

    status = bridge("get_goal_status")["approval"]
    require(status.get("status") == "APPROVED" and status.get("goal") == charter
            and not status.get("goalActiveClaim"), "P91_EXISTING_OWNER_GOAL_NOT_READY")

    with tempfile.TemporaryDirectory(prefix="disdex-p91-certificate-") as directory:
        work = Path(directory)
        private_write(work / "key", env["P91_VPS_KEY"])
        private_write(work / "hosts", env["P91_VPS_KNOWN_HOSTS"])
        port = check(env.get("P91_VPS_PORT") or "22", r"[0-9]{1,5}", "P91_SSH_PORT_INVALID")
        require(1 <= int(port) <= 65535, "P91_SSH_PORT_INVALID")
        options = ["-i", str(work / "key"), "-o", "IdentitiesOnly=yes", "-o", "BatchMode=yes",
                   "-o", "StrictHostKeyChecking=yes", "-o", f"UserKnownHostsFile={work / 'hosts'}",
                   "-o", "ConnectTimeout=12"]
        host = "root@" + HOST
        ssh = ["ssh", "-T", "-p", port, *options, host]
        stage = subprocess.check_output([*ssh, "mktemp -d /tmp/disdex-pengu-p91.XXXXXXXX"], text=True).strip()
        require(re.fullmatch(r"/tmp/disdex-pengu-p91\.[A-Za-z0-9]{8}", stage) is not None, "P91_ROOT_STAGE_INVALID")
        staged = [stage + "/" + f.name for f in files]
        claimed = done = False
        try:
            subprocess.run(["scp", "-q", "-P", port, *options, *map(str, files), host + ":" + stage + "/"],
                           check=True, timeout=70)
            subprocess.run([*ssh, shlex.join(["chmod", "0400", *staged])], check=True, timeout=20)
            args = ["python3", "-B", stage + "/disdex_pengu_p91_certificate.py", candidate, run, ci, campaign_hash]
            expected = "P91_CERTIFICATE_PREFLIGHT_PASS"
            before = subprocess.run([*ssh, shlex.join([*args, "preflight"])], check=True,
                                    stdout=subprocess.PIPE, timeout=150)
            preflight = json.loads(before.stdout)
            require(preflight.get("status") == expected and preflight.get("sourceSha") == SOURCE
                    and preflight["signedFlat"]["positions"] == preflight["signedFlat"]["orders"] == 0,
                    "P91_CERTIFICATE_PREFLIGHT_INVALID")
            print(json.dumps(preflight), flush=True)
            if mode == "preflight":
                return
            try:
                result = bridge("claim_goal_release", target_sha=candidate, ci_run_id=ci,
                                plan_sha256=campaign_hash, execution_plan_sha256=plan_hash,
                                run_id=run, orders_enabled=False)
                claimed = True
            except BaseException:
                active = bridge("get_goal_status")["approval"].get("goalActiveClaim") or {}
                claimed = active.get("runId") == run
                raise
            require(result.get("candidateSha") == candidate and result.get("runId") == run
                    and result.get("signedPlanSha256") == plan_hash and result.get("ordersEnabled") is False,
                    "P91_OWNER_SIGNATURE_IDENTITY_MISMATCH")
            signature = check(result.get("token"), r"[A-Za-z0-9+/]{1,16382}={0,2}", "P91_OWNER_TOKEN_INVALID")
            output = subprocess.run([*ssh, shlex.join([*args, "publish"])], input=(signature + "\n").encode("ascii"),
                                    stdout=subprocess.PIPE, check=True, timeout=360)
            rows = [json.loads(line) for line in output.stdout.splitlines()]
            final = rows[-1]
            require(final.get("status") == "P91_CERTIFICATE_PUBLISHED" and final.get("sourceSha") == SOURCE
                    and final.get("planSha256") == plan_hash and final.get("ordersEnabled") is False
                    and all(final.get(key) == 0 for key in ("ordersSent", "cancelsSent", "positionChangesSent")),
                    "P91_CERTIFICATE_RECEIPT_INVALID")
            print(json.dumps(final), flush=True)
            done = True
        finally:
            if claimed:
                finished = bridge("finish_goal_release", run_id=run, outcome="success" if done else "failure", final=False)
                require(finished.get("status") == "APPROVED", "P91_OWNER_PURPOSE_NOT_RELEASED")
            if done or not claimed:
                subprocess.run([*ssh, shlex.join(["rm", "-f", "--", *staged])], timeout=25, check=False)
                subprocess.run([*ssh, shlex.join(["rmdir", "--", stage])], timeout=25, check=False)


if __name__ == "__main__":
    main()

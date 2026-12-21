"""Transport a signed, digest-bound V4 engine overlay through the Owner bridge."""
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tempfile
from urllib.error import HTTPError

from disdex_aster_capacity_joint_approval import BUNDLE_GOAL, CHARTERS
from disdex_aster_capacity_root_action import bridge_failure_reason
from disdex_v4_hype_contention_overlay import ENGINE, v4
from disdex_v4_inj_protected_action import relay
from disdex_v4_scoped_certification_action import HOST, REPO, api_json, check, hash_bytes, private_write, read_regular, require, verify_runtime_ci

EXECUTOR = "disdex_v4_hype_contention_overlay.py"


def execute(env):
    require(tuple(env[k] for k in ("GITHUB_REPOSITORY", "GITHUB_REF", "GITHUB_ACTOR", "GITHUB_EVENT_NAME"))
            == (REPO, "refs/heads/master", "dunamishajime-bit", "workflow_dispatch"), "V4_CONTENTION_ROUTE_INVALID")
    run, ci, patch_ci = [check(env[k], r"[0-9]{1,20}", "V4_CONTENTION_RUN_INVALID")
                         for k in ("GITHUB_RUN_ID", "CONTROL_CI", "RUNTIME_PATCH_CI")]
    candidate, patch_sha = [check(env[k], r"[a-f0-9]{40}", "V4_CONTENTION_SHA_INVALID")
                            for k in ("CONTROL_SHA", "RUNTIME_PATCH_SHA")]
    workspace = Path.cwd()
    owner, runtime = workspace / "owner-plan-candidate", workspace / "runtime-patch"
    for path, sha in ((owner, candidate), (runtime, patch_sha)):
        require(subprocess.check_output(["git", "-C", str(path), "rev-parse", "HEAD"], text=True).strip() == sha,
                "V4_CONTENTION_CHECKOUT_MISMATCH")
    raw = read_regular(owner / "docs/implementation/v4-inj-protected-cutover/hype-contention-plan.json")
    plan = json.loads(raw)
    campaign = read_regular(owner / "docs/implementation/goal-campaigns" / (BUNDLE_GOAL + ".json"))
    charter, goal = CHARTERS[BUNDLE_GOAL], json.loads(campaign)
    plan_digest, campaign_digest = hash_bytes(raw), hash_bytes(campaign)
    require(plan["schema"] == "disdex-v4-hype-contention-overlay/v1" and plan["sourceSha"] == v4.SOURCE
            and plan["scope"] == v4.SCOPE and plan["patchSourceSha"] == patch_sha and plan["ordersEnabled"] is True
            and goal["runtimeSourceSha"] == v4.SOURCE and goal["executionPlanSha256"] == plan_digest
            and goal["goalFingerprint"] == charter["fingerprint"] and goal["ordersEnabled"] is True
            and all(goal[k] == charter[k] for k in ("kind", "operation", "scope", "subject", "target")),
            "V4_CONTENTION_CAMPAIGN_MISMATCH")
    verify_runtime_ci(env["GITHUB_TOKEN"], ci, candidate)
    verify_runtime_ci(env["GITHUB_TOKEN"], patch_ci, patch_sha)
    payload = read_regular(runtime / ENGINE)
    require(plan["filesSha256"] == {ENGINE: hash_bytes(payload)} and EXECUTOR in plan["executorsSha256"]
            and len(plan["executorsSha256"]) <= 50, "V4_CONTENTION_PACKET_MISMATCH")
    packet = {"plan.json": raw, Path(ENGINE).name + ".src": payload}
    for name, digest in plan["executorsSha256"].items():
        check(name, r"disdex_[a-z0-9_]+\.py", "V4_CONTENTION_EXECUTOR_FILENAME_INVALID")
        path = Path("scripts/ops/deploy") / name
        packet[name] = read_regular(workspace / path)
        require(hash_bytes(packet[name]) == digest and packet[name] == read_regular(owner / path), "V4_CONTENTION_EXECUTOR_MISMATCH")

    def bridge(action, **fields):
        try:
            result = api_json(f"https://{HOST}/api/system/deploy-approval", env["DISDEX_OWNER_BRIDGE"],
                              {"action": action, "goal_id": BUNDLE_GOAL, **fields})
        except HTTPError as error:
            raise ValueError("V4_CONTENTION_" + bridge_failure_reason(error).removeprefix("CAPACITY_")) from None
        require(result.get("ok") is True, "V4_CONTENTION_OWNER_BRIDGE_FAILED")
        return result

    approved = bridge("get_goal_status")["approval"]
    require(approved.get("status") == "APPROVED" and approved.get("goal") == charter
            and not approved.get("goalActiveClaim"), "V4_CONTENTION_OWNER_GOAL_NOT_READY")
    claimed = False

    def sign():
        nonlocal claimed
        try:
            result = bridge("claim_goal_release", ci_run_id=ci, target_sha=candidate, run_id=run,
                            plan_sha256=campaign_digest, execution_plan_sha256=plan_digest, orders_enabled=True)
            claimed = True
        except Exception:
            claim = bridge("get_goal_status")["approval"].get("goalActiveClaim") or {}
            claimed = claim.get("runId") == run
            raise
        require(result.get("candidateSha") == candidate and result.get("signedPlanSha256") == plan_digest
                and result.get("runId") == run and result.get("ordersEnabled") is True, "V4_CONTENTION_TOKEN_SCOPE_INVALID")
        return check(result.get("token"), r"[A-Za-z0-9+/]{1,16382}={0,2}", "V4_CONTENTION_TOKEN_INVALID")

    port = check(env.get("DISDEX_VPS_PORT") or "22", r"[0-9]{1,5}", "V4_CONTENTION_PORT_INVALID")
    require(0 < int(port) < 65536 and env["DISDEX_VPS_HOST"] == HOST, "V4_CONTENTION_HOST_MISMATCH")
    with tempfile.TemporaryDirectory(prefix="disdex-v4-contention-") as directory:
        work = Path(directory)
        private_write(work / "key", env["DISDEX_VPS_KEY"])
        private_write(work / "hosts", env["DISDEX_VPS_KNOWN_HOSTS"])
        for name, data in packet.items():
            (work / name).write_bytes(data)
            (work / name).chmod(0o400)
        opts = ["-i", str(work / "key"), "-o", "IdentitiesOnly=yes", "-o", "BatchMode=yes",
                "-o", "StrictHostKeyChecking=yes", "-o", "UserKnownHostsFile=" + str(work / "hosts"), "-o", "ConnectTimeout=12"]
        destination = "root@" + HOST
        ssh = ["ssh", "-T", "-p", port, *opts, destination]
        stage = subprocess.check_output([*ssh, "mktemp -d /tmp/disdex-v4-contention.XXXXXXXX"], text=True).strip()
        check(stage, r"/tmp/disdex-v4-contention\.[A-Za-z0-9]{8}", "V4_CONTENTION_STAGE_INVALID")
        remote = [stage + "/" + name for name in packet]
        done = False
        try:
            subprocess.run(["scp", "-q", "-P", port, *opts, *[str(work / n) for n in packet], destination + ":" + stage + "/"],
                           check=True, timeout=65)
            subprocess.run([*ssh, shlex.join(["chmod", "0400", *remote])], check=True, timeout=30)
            command = shlex.join(["python3", "-B", stage + "/" + EXECUTOR, candidate, run, ci, campaign_digest, "reduce-hype-contention"])
            receipt = relay([*ssh, command], sign, mode="cutover")
            require(receipt.get("patchSourceSha") == patch_sha and receipt.get("holdSha256") == plan["holdSha256"],
                    "V4_CONTENTION_FINAL_RECEIPT_MISMATCH")
            done = True
        finally:
            if claimed:
                result = bridge("finish_goal_release", run_id=run, outcome="success" if done else "failure", final=False)
                require(result.get("status") == "APPROVED", "V4_CONTENTION_OWNER_CLAIM_NOT_RELEASED")
            subprocess.run([*ssh, shlex.join(["rm", "-f", "--", *remote])], check=True, timeout=30)
            subprocess.run([*ssh, shlex.join(["rmdir", "--", stage])], check=True, timeout=30)


if __name__ == "__main__":
    try:
        execute(os.environ)
    except Exception as exc:
        why = str(exc)
        sys.exit(why if re.fullmatch(r"[A-Z][A-Z_0-9:]{3,125}", why) else "V4_CONTENTION_ACTION_BLOCKED")

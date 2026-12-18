"""Official GitHub transport for the Q102-only Guard cutover."""
import json
import os
from pathlib import Path
import re
import selectors
import shlex
import subprocess
import tempfile
import time

from disdex_aster_capacity_joint_approval import BUNDLE_GOAL, CHARTERS, HYPE_GOAL
import disdex_hype_guard_prepared_cutover as hype
import disdex_v52_guard_prepared_cutover as v52
import disdex_q102_qaon7_cutover as qaon7
from disdex_q102_guard_cutover import (
    FET_SCOPE, IDLE_SCOPE, PENGU_SCOPE, SCOPE, SOURCE, V52_CAPITAL_SCHEMA,
    V52_CAPITAL_SOURCE, V52_CAPITAL_V4_COMPANION, gate, validate_plan,
)
from disdex_v4_scoped_certification_action import (
    HOST, REPO, api_json, check, hash_bytes, private_write, read_regular, require, verify_runtime_ci,
)


def run_root(command, mode, sign, *, scope=SCOPE, source=SOURCE, qaon7_required=False):
    receipt = None
    signatures = 0
    with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0) as p:
        try:
            pending = b""
            deadline = time.monotonic() + (1500 if mode == "execute" else 150)
            with selectors.DefaultSelector() as selector:
                selector.register(p.stdout, selectors.EVENT_READ)
                while time.monotonic() < deadline:
                    if not selector.select(4):
                        continue
                    chunk = os.read(p.stdout.fileno(), 16_384)
                    if not chunk:
                        break
                    pending += chunk
                    require(len(pending) <= 65_536, "Q102_GUARD_ROOT_RECEIPT_LIMIT")
                    while b"\n" in pending:
                        line, pending = pending.split(b"\n", 1)
                        row = json.loads(line)
                        status = row.get("status")
                        first = "Q102_GUARD_READY_FOR_SIGNATURE"
                        fresh = "Q102_GUARD_READY_FOR_FRESH_SIGNATURE"
                        complete = "CAPACITY_JOINT_AUTHORITY_COMMITTED"
                        require(row.get("scope") == scope and row.get("sourceSha") == source
                                and status in (first, fresh, complete, "Q102_GUARD_PREFLIGHT_PASS"),
                                "Q102_GUARD_ROOT_RECEIPT_UNEXPECTED")
                        print(json.dumps(row, sort_keys=True), flush=True)
                        if status in (first, fresh):
                            require(mode == "execute" and receipt is None and signatures == (0 if status == first else 1),
                                    "Q102_GUARD_SIGNATURE_SEQUENCE_INVALID")
                            p.stdin.write(sign().encode("ascii") + b"\n")
                            p.stdin.flush()
                            signatures += 1
                        elif receipt is None:
                            receipt = row
                        else:
                            raise ValueError("Q102_GUARD_DUPLICATE_RECEIPT")
            rc = p.wait(timeout=15)
            expected = "Q102_GUARD_PREFLIGHT_PASS" if mode == "preflight" else "CAPACITY_JOINT_AUTHORITY_COMMITTED"
            require(rc == 0 and not pending and receipt and receipt["status"] == expected
                    and signatures == (0 if mode == "preflight" else 2)
                    and all(type(receipt.get(k)) is int and receipt[k] == 0
                            for k in ("ordersSent", "cancelsSent", "positionChangesSent")),
                    "Q102_GUARD_ROOT_TRANSACTION_FAILED")
            if mode == "execute":
                cycles = receipt.get("cycles") or []
                require(len(cycles) == 3 and cycles == sorted(set(cycles)) and receipt["ordersEnabled"] is True,
                        "Q102_GUARD_POST_SWITCH_EVIDENCE_INVALID")
                if qaon7_required:
                    require(type(receipt.get("fetPid")) is int and receipt["fetPid"] > 0
                            and receipt.get("fetQ102Pin") == source,
                            "QAON7_FET_POST_SWITCH_EVIDENCE_INVALID")
        finally:
            if p.poll() is None:
                p.stdin.close()
                try:
                    p.wait(timeout=100)
                except subprocess.TimeoutExpired:
                    p.terminate()
                    p.wait(timeout=15)


def main():
    env = os.environ
    require(tuple(env.get(k) for k in ("GITHUB_REPOSITORY", "GITHUB_REF", "GITHUB_ACTOR", "GITHUB_EVENT_NAME"))
            == (REPO, "refs/heads/master", "dunamishajime-bit", "workflow_dispatch"),
            "Q102_GUARD_PROTECTED_WORKFLOW_REQUIRED")
    candidate = check(env.get("Q102_CONTROL_SHA"), r"[0-9a-f]{40}", "Q102_GUARD_CONTROL_INVALID")
    ci = check(env.get("Q102_CONTROL_CI"), r"[0-9]{1,20}", "Q102_GUARD_CI_INVALID")
    run = check(env.get("GITHUB_RUN_ID"), r"[0-9]{1,20}", "Q102_GUARD_RUN_ID_INVALID")
    mode = check(env.get("Q102_MODE"), r"preflight|execute", "Q102_GUARD_MODE_INVALID")
    require(subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip() == candidate
            and env.get("Q102_VPS_HOST") == HOST, "Q102_GUARD_CONTROL_OR_HOST_MISMATCH")
    checkout = Path.cwd()
    scope = env.get("GUARD_TARGET_SCOPE", SCOPE)
    identity = {
        SCOPE: ("q102-peer-guard", SOURCE, "48329006258"),
        PENGU_SCOPE: ("pengu-p91-peer-guard", gate.P91_GUARD_RUNTIME, "48329005615"),
        hype.SCOPE: ("hype-native-guard-cutover", hype.SOURCE, "48329005450"),
        v52.SCOPE: ("v52-peer-guard", SOURCE, "48329006258"),
        FET_SCOPE: ("fet-peer-guard", SOURCE, "48329006258"),
        IDLE_SCOPE: ("idle-peer-guard", gate.IDLE_VOLUME_SOURCE_SHA, "48386026145"),
    }
    require(scope in identity, "SCOPED_GUARD_RUNNER_INVALID")
    directory, source, runtime_ci = identity[scope]
    v52_capital = env.get("V52_CAPITAL_RECOVERY") == "true"
    qaon7_required = env.get("Q102_QAON7_RECOVERY") == "true"
    if v52_capital:
        require(scope == v52.SCOPE, "V52_CAPITAL_SCOPE_REQUIRED")
        directory, source, runtime_ci = "v52-stable4-capital", V52_CAPITAL_SOURCE, "49282877594"
    if qaon7_required:
        require(scope == SCOPE and not v52_capital, "QAON7_RECOVERY_SCOPE_REQUIRED")
        directory, source, runtime_ci = "q102-qaon7-live", qaon7.SOURCE, "50274161382"
    goal_id = HYPE_GOAL if scope == hype.SCOPE else BUNDLE_GOAL
    plan_path = checkout / "docs/implementation" / directory / "plan.json"
    campaign_path = checkout / "docs/implementation/goal-campaigns" / (goal_id + ".json")
    raw, campaign_raw = read_regular(plan_path), read_regular(campaign_path)
    plan, campaign = json.loads(raw), json.loads(campaign_raw)
    validate_plan(plan)
    require((plan["schema"] == V52_CAPITAL_SCHEMA) == v52_capital, "V52_CAPITAL_PLAN_MODE_MISMATCH")
    require((plan["schema"] == qaon7.SCHEMA) == qaon7_required, "QAON7_PLAN_MODE_MISMATCH")
    plan_hash, campaign_hash = hash_bytes(raw), hash_bytes(campaign_raw)
    charter = CHARTERS[goal_id]
    require(plan["scope"] == scope and plan["sourceSha"] == source and plan["ordersEnabled"] is True
            and campaign["runtimeSourceSha"] == source and campaign["ordersEnabled"] is True
            and campaign["executionPlanSha256"] == plan_hash
            and all(campaign[k] == charter[k] for k in ("kind", "operation", "scope", "subject"))
            and campaign["goalFingerprint"] == charter["fingerprint"], "Q102_GUARD_EXACT_CAMPAIGN_REQUIRED")
    verify_runtime_ci(env["GITHUB_TOKEN"], ci, candidate)
    verify_runtime_ci(env["GITHUB_TOKEN"], runtime_ci, source)
    if v52_capital:
        verify_runtime_ci(env["GITHUB_TOKEN"], "49184642107", V52_CAPITAL_V4_COMPANION)
    if qaon7_required:
        verify_runtime_ci(env["GITHUB_TOKEN"], "49683579476", qaon7.V4_COMPANION)
        verify_runtime_ci(env["GITHUB_TOKEN"], "48329006258", qaon7.FET_SHA)
    if scope == hype.SCOPE:
        verify_runtime_ci(env["GITHUB_TOKEN"], "48302880204", "feb2a1de035ec3f504049398876c28ccef6136f4")
    if scope == PENGU_SCOPE:
        base = f"https://api.github.com/repos/{REPO}/actions/runs/48324615675"
        ci_run = api_json(base, env["GITHUB_TOKEN"])
        jobs = api_json(base + "/jobs", env["GITHUB_TOKEN"]).get("jobs", [])
        require(ci_run.get("head_sha") == source and ci_run.get("status") == "completed"
                and ci_run.get("conclusion") == "success"
                and any(job.get("name") == "source-and-safety" and job.get("conclusion") == "success"
                        for job in jobs), "PENGU_P91_SOURCE_AND_SAFETY_CI_REQUIRED")
    files = [plan_path]
    issuer = None
    for name, digest in plan["executorsSha256"].items():
        is_issuer = scope == IDLE_SCOPE and name == gate.BUNDLE_IDLE_CONTROL_ISSUER
        require(is_issuer or re.fullmatch(r"disdex_[a-z0-9_]+\.py", name) is not None,
                "Q102_GUARD_EXECUTOR_NAME_INVALID")
        path = checkout / "scripts/ops/deploy" / name
        require(hash_bytes(read_regular(path)) == digest, "Q102_GUARD_EXECUTOR_HASH_CHANGED")
        files.append(path)
        if is_issuer:
            issuer = path
    require(scope != IDLE_SCOPE or issuer is not None, "IDLE_GUARD_ISSUER_MANIFEST_REQUIRED")

    def bridge(action, **body):
        result = api_json(f"https://{HOST}/api/system/deploy-approval", env["Q102_OWNER_BRIDGE"],
                          {"action": action, "goal_id": goal_id, **body})
        require(result.get("ok") is True, "Q102_GUARD_OWNER_BRIDGE_FAILED")
        return result

    status = bridge("get_goal_status")["approval"]
    require(status.get("status") == "APPROVED" and status.get("goal") == charter
            and not status.get("goalActiveClaim"), "Q102_GUARD_EXISTING_OWNER_GOAL_NOT_READY")
    claimed = False

    def sign():
        nonlocal claimed
        try:
            result = bridge("claim_goal_release", target_sha=candidate, ci_run_id=ci, plan_sha256=campaign_hash,
                            execution_plan_sha256=plan_hash, run_id=run, orders_enabled=True)
            claimed = True
        except BaseException:
            active = bridge("get_goal_status")["approval"].get("goalActiveClaim") or {}
            claimed = active.get("runId") == run
            raise
        require(result.get("candidateSha") == candidate and result.get("runId") == run
                and result.get("signedPlanSha256") == plan_hash and result.get("ordersEnabled") is True,
                "Q102_GUARD_OWNER_SIGNATURE_IDENTITY_MISMATCH")
        return check(result.get("token"), r"[A-Za-z0-9+/]{1,16382}={0,2}", "Q102_GUARD_OWNER_TOKEN_INVALID")

    with tempfile.TemporaryDirectory(prefix="disdex-q102-guard-") as directory:
        work = Path(directory)
        private_write(work / "key", env["Q102_VPS_KEY"])
        private_write(work / "hosts", env["Q102_VPS_KNOWN_HOSTS"])
        port = check(env.get("Q102_VPS_PORT") or "22", r"[0-9]{1,5}", "Q102_GUARD_SSH_PORT_INVALID")
        require(1 <= int(port) <= 65535, "Q102_GUARD_SSH_PORT_INVALID")
        options = ["-i", str(work / "key"), "-o", "IdentitiesOnly=yes", "-o", "BatchMode=yes",
                   "-o", "StrictHostKeyChecking=yes", "-o", f"UserKnownHostsFile={work / 'hosts'}",
                   "-o", "ConnectTimeout=12"]
        host = "root@" + HOST
        ssh = ["ssh", "-T", "-p", port, *options, host]
        stage = subprocess.check_output([*ssh, "mktemp -d /tmp/disdex-q102-guard.XXXXXXXX"], text=True).strip()
        require(re.fullmatch(r"/tmp/disdex-q102-guard\.[A-Za-z0-9]{8}", stage), "Q102_GUARD_ROOT_STAGE_INVALID")
        staged = [stage + "/" + f.name for f in files]
        done = False
        try:
            subprocess.run(["scp", "-q", "-P", port, *options, *map(str, files), host + ":" + stage + "/"],
                           check=True, timeout=70)
            subprocess.run([*ssh, shlex.join(["chmod", "0400", *staged])], check=True, timeout=20)
            if issuer is not None:
                subprocess.run([*ssh, shlex.join(["chmod", "0444", stage + "/" + issuer.name])], check=True, timeout=20)
            args = ["python3", "-B", stage + "/disdex_q102_guard_cutover.py", candidate, run, ci, campaign_hash, mode]
            run_root([*ssh, shlex.join(args)], mode, sign, scope=scope, source=source, qaon7_required=qaon7_required)
            done = True
        finally:
            if claimed:
                finished = bridge("finish_goal_release", run_id=run, outcome="success" if done else "failure", final=False)
                require(finished.get("status") == "APPROVED", "Q102_GUARD_OWNER_PURPOSE_NOT_RELEASED")
            if done or not claimed:
                subprocess.run([*ssh, shlex.join(["rm", "-f", "--", *staged])], timeout=25, check=False)
                subprocess.run([*ssh, shlex.join(["rmdir", "--", stage])], timeout=25, check=False)


if __name__ == "__main__":
    import sys
    try:
        main()
    except Exception as error:
        reason = str(error)
        sys.exit(reason if re.fullmatch(r"[A-Z][A-Z_0-9]{3,125}", reason) else "Q102_GUARD_PROTECTED_ACTION_FAILED")

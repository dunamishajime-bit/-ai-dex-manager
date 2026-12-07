"""Protected transport for the fixed Q102 flat pending incident."""
import base64
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tempfile

from disdex_q102_flat_pending_recovery import COUNTERS, SOURCE_FILES, STAGING, load_plan
from disdex_v4_scoped_certification_action import (
    HOST, REPO, api_json, check, hash_bytes, is_monitor_binding_goal, private_write,
    read_regular, require, verify_runtime_ci,
)

ROOT_FILES = ("disdex_q102_flat_pending_recovery.py", "disdex_runner_scoped_order_enable.py",
              "disdex_stable4_dd30_monitor_cutover.py", "disdex_v4_companion_dd.py",
              "disdex_stable4_live_dd_prepare.py", "disdex_owner_approval.py", "disdex_deployment_contract.py")
GOAL = "8b007d5a-f46c-4752-9f71-70d3967712c0"
STAGE = """import base64, json, os, stat, sys
from pathlib import Path
packet = Path(sys.argv[1])
packet.parent.mkdir(mode=0o700, exist_ok=True)
meta = packet.parent.lstat()
if packet.parent.resolve() != packet.parent or not stat.S_ISDIR(meta.st_mode) or meta.st_uid != 0 or meta.st_mode & 0o077:
    raise SystemExit('Q102_REPAIR_STORAGE_UNTRUSTED')
packet.mkdir(mode=0o700)
for filename, payload in json.load(sys.stdin).items():
    if Path(filename).name != filename or filename in ('.', '..'):
        raise SystemExit('Q102_REPAIR_PACKET_FILENAME_INVALID')
    with os.fdopen(os.open(packet / filename, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600), 'wb') as file:
        file.write(base64.b64decode(payload, validate=True))
"""


def main(env):
    require((env.get("GITHUB_REPOSITORY"), env.get("GITHUB_REF"), env.get("GITHUB_ACTOR"), env.get("GITHUB_EVENT_NAME"))
            == (REPO, "refs/heads/master", "dunamishajime-bit", "workflow_dispatch"), "PROTECTED_WORKFLOW_REQUIRED")
    candidate = check(env.get("Q102_CANDIDATE_SHA"), r"[a-f0-9]{40}", "Q102_REPAIR_CONTROL_SHA_INVALID")
    ci = check(env.get("Q102_CI_RUN_ID"), r"[0-9]{1,20}", "Q102_REPAIR_CI_INVALID")
    run = check(env.get("GITHUB_RUN_ID"), r"[0-9]{1,20}", "Q102_REPAIR_RUN_ID_INVALID")
    attempt = check(env.get("GITHUB_RUN_ATTEMPT"), r"[0-9]{1,8}", "Q102_REPAIR_ATTEMPT_INVALID")
    mode = check(env.get("Q102_MODE"), r"preflight|execute", "Q102_REPAIR_MODE_INVALID")
    port = check(env.get("DISDEX_VPS_PORT") or "22", r"[0-9]{1,5}", "Q102_REPAIR_PORT_INVALID")
    require(0 < int(port) < 65536 and env.get("DISDEX_VPS_HOST") == HOST, "VPS_IDENTITY_MISMATCH")
    data = Path.cwd() / "owner-plan-candidate"
    head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=data, text=True).strip()
    require(head == candidate, "Q102_REPAIR_CONTROL_SHA_MISMATCH")
    plan_raw = read_regular(data / "docs/implementation/q102-flat-pending-recovery/plan.json")
    plan = load_plan(plan_raw)
    goal_raw = read_regular(data / "docs/implementation/goal-campaigns" / f"{GOAL}.json")
    goal = json.loads(goal_raw)
    plan_hash = hash_bytes(plan_raw)
    require(is_monitor_binding_goal("bind-dd", goal) and goal.get("executionPlanSha256") == plan_hash
            and goal.get("runtimeSourceSha") == plan["runtimeSha"], "Q102_REPAIR_GOAL_PLAN_MISMATCH")
    for relative in SOURCE_FILES:
        require(hash_bytes(read_regular(Path.cwd() / relative)) == plan["sourceSha256"][relative],
                "Q102_REPAIR_TRUSTED_BUILD_SOURCE_CHANGED")
    verify_runtime_ci(env["GITHUB_TOKEN"], ci, candidate)

    def bridge(action, **body):
        result = api_json(f"https://{HOST}/api/system/deploy-approval", env["DISDEX_OWNER_BRIDGE"],
                          {"action": action, "goal_id": GOAL, **body})
        require(result.get("ok") is True, "Q102_REPAIR_OWNER_BRIDGE_FAILED")
        return result

    record = bridge("get_goal_status")["approval"]
    require(record.get("status") == "APPROVED" and not record.get("goalActiveClaim")
            and is_monitor_binding_goal("bind-dd", record.get("goal", {})), "Q102_REPAIR_OWNER_GOAL_NOT_READY")
    packet_id = hash_bytes(f"q102:{run}:{attempt}".encode())[:32]
    packet = str(STAGING / packet_id)
    with tempfile.TemporaryDirectory(prefix="q102-repair-") as directory:
        work = Path(directory)
        private_write(work / "key", env["DISDEX_VPS_KEY"])
        private_write(work / "known_hosts", env["DISDEX_VPS_KNOWN_HOSTS"])
        bundle = work / "recovery.cjs"
        subprocess.run(["node", "node_modules/esbuild/bin/esbuild", SOURCE_FILES[1], "--bundle", "--platform=node",
                        "--format=cjs", "--packages=external", "--outfile=" + str(bundle)], check=True, timeout=30)
        payload = {"plan.json": plan_raw, "recovery.cjs": bundle.read_bytes()}
        payload.update((name, Path(__file__).with_name(name).read_bytes()) for name in ROOT_FILES)
        ssh = ["ssh", "-T", "-i", str(work / "key"), "-o", "BatchMode=yes", "-o", "IdentitiesOnly=yes",
               "-o", "StrictHostKeyChecking=yes", "-o", "UserKnownHostsFile=" + str(work / "known_hosts"),
               "-o", "ConnectTimeout=12", "-p", port, "root@" + HOST]

        def remote(argv, data=None, timeout=45, capture=False):
            return subprocess.run(ssh + [shlex.join(argv)], input=data, check=True, timeout=timeout,
                                  stdout=subprocess.PIPE if capture else None)

        remote(["python3", "-c", STAGE, packet], json.dumps({name: base64.b64encode(raw).decode()
                                                            for name, raw in payload.items()}).encode())
        claimed = finished = False
        try:
            try:
                claim = bridge("claim_goal_release", ci_run_id=ci, target_sha=candidate, plan_sha256=hash_bytes(goal_raw),
                               execution_plan_sha256=plan_hash, run_id=run, orders_enabled=False)
                claimed = True
            except Exception:
                active = bridge("get_goal_status")["approval"].get("goalActiveClaim") or {}
                claimed = active.get("runId") == run
                raise
            require(claim.get("candidateSha") == candidate and claim.get("signedPlanSha256") == plan_hash
                    and claim.get("runId") == run and claim.get("ordersEnabled") is False, "Q102_REPAIR_CLAIM_MISMATCH")
            token = check(claim.get("token"), r"[A-Za-z0-9+/]{1,16382}={0,2}", "Q102_REPAIR_TOKEN_INVALID")
            receipt = remote(["python3", "-B", packet + "/" + ROOT_FILES[0], packet_id, candidate, mode],
                             token.encode(), timeout=420, capture=True)
            result = json.loads(receipt.stdout)
            expected = "Q102_FLAT_PENDING_REPAIR_STARTED" if mode == "execute" else "Q102_FLAT_PENDING_REPAIR_PREFLIGHT_PASS"
            require(result.get("status") == expected and result.get("sourceSha") == plan["runtimeSha"]
                    and result.get("ordersEnabled") is False and result.get("existingAuthorityPreserved") is True
                    and all(type(result.get(key)) is int and result[key] == 0 for key in COUNTERS),
                    "Q102_REPAIR_ROOT_RECEIPT_MISMATCH")
            print(json.dumps(result, sort_keys=True), flush=True)
            finished = True
        finally:
            try:
                remote(["/usr/bin/rm", "-f", "--", *(packet + "/" + name for name in payload if name != "plan.json")])
            finally:
                if claimed:
                    final = bridge("finish_goal_release", run_id=run, outcome="success" if finished else "failure", final=False)
                    require(final.get("status") == "APPROVED", "Q102_REPAIR_OWNER_PURPOSE_NOT_RELEASED")


if __name__ == "__main__":
    try:
        main(os.environ)
    except Exception as error:
        reason = str(error)
        sys.exit(reason if re.fullmatch(r"[A-Z][A-Z_0-9]{3,160}", reason) else "Q102_REPAIR_ACTION_BLOCKED")

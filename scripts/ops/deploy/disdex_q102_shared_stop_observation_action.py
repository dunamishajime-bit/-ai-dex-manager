"""Dispatch the CI-reviewed Q102 read-only shared STOP projection."""
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tempfile

from disdex_q102_protected_stop_action import FILES as Q102_FILES, bridge, github_ci, sha
from disdex_runner_scoped_order_enable import DEPLOYMENT_TARGET, require
import disdex_q102_shared_stop_observation as monitor


DRIVER = "disdex_q102_shared_stop_observation.py"
ACTION = "disdex_q102_shared_stop_observation_action.py"
FILES = (*Q102_FILES, DRIVER, ACTION)
WORKFLOW = ".github/workflows/disdex-q102-shared-stop-observation.yml"
GOAL_CI = ".github/workflows/disdex-owner-goal-candidate-ci.yml"
PLAN = "docs/implementation/q102-shared-stop-observation/plan.json"
MODULE = "lib/resident-stop-observation.ts"


def owner_call(action, **fields):
    return bridge(action, goal_id=monitor.GOAL, **fields)


def main():
    env = os.environ
    mode, candidate, ci, contract_ci = (env[key] for key in ("MODE", "CANDIDATE", "CI", "CONTRACT_CI"))
    run, control = env["GITHUB_RUN_ID"], env["GITHUB_SHA"]
    port = env.get("PORT") or "22"
    require(mode in ("preflight", "apply") and env["HOST"] == DEPLOYMENT_TARGET
            and port.isdecimal() and 0 < int(port) < 65536
            and all(re.fullmatch("[a-f0-9]{40}", x) for x in (candidate, control))
            and all(re.fullmatch("[0-9]{1,20}", x) for x in (run, ci, contract_ci)), "Q102_OBSERVER_WORKFLOW_INPUT_INVALID")
    for cwd, expected in ((".", control), ("candidate", candidate)):
        require(subprocess.check_output(["git", "-C", cwd, "rev-parse", "HEAD"],
                                        text=True).strip() == expected, "Q102_OBSERVER_CHECKOUT_CHANGED")
    github_ci(ci, candidate, GOAL_CI)
    github_ci(contract_ci, candidate, WORKFLOW)
    plan = (Path("candidate") / PLAN).read_bytes()
    patch = (Path("candidate") / MODULE).read_bytes()
    campaign = Path("candidate/docs/implementation/goal-campaigns", monitor.GOAL + ".json").read_bytes()
    desc = json.loads(campaign)
    require(json.loads(plan) == monitor.expected_plan(patch)
            and desc.get("operation") == monitor.OPERATION and desc.get("scope") == monitor.SCOPE
            and desc.get("ordersEnabled") is False and desc.get("executionPlanSha256") == sha(plan)
            and desc.get("goalFingerprint") == monitor.FINGERPRINT, "Q102_OBSERVER_WORKFLOW_PLAN_CHANGED")
    for rel in (WORKFLOW, PLAN, MODULE, *("scripts/ops/deploy/" + name for name in FILES)):
        require(subprocess.check_output(["git", "-C", "candidate", "show", "HEAD:" + rel], timeout=20)
                == Path(rel).read_bytes(), "Q102_OBSERVER_REVIEWED_PAYLOAD_CHANGED")
    approval = owner_call("get_goal_status")["approval"]
    require(approval.get("status") == "APPROVED" and not approval.get("goalActiveClaim")
            and approval.get("goal", {}).get("fingerprint") == monitor.FINGERPRINT,
            "Q102_OBSERVER_WORKFLOW_OWNER_GOAL_UNAVAILABLE")
    stage = f"/run/disdex-q102-shared-stop-observation/{run}"
    with tempfile.TemporaryDirectory(prefix="q102-shared-stop-") as directory:
        work = Path(directory)
        for name, key in (("ssh-key", "ROOT_KEY"), ("host-keys", "HOST_KEYS")):
            secret = env[key].strip().replace("\r", "")
            require(secret, "Q102_OBSERVER_WORKFLOW_SSH_CREDENTIAL_UNAVAILABLE")
            (work / name).write_text(secret + "\n", encoding="utf-8")
            (work / name).chmod(0o600)
        payload = {name: (Path("scripts/ops/deploy") / name).read_bytes() for name in FILES}
        payload.update({"plan.json": plan, "observation.ts": patch})
        (work / "sha256sums").write_text("".join(f"{sha(raw)}  {name}\n" for name, raw in payload.items()))
        for name, raw in payload.items():
            (work / name).write_bytes(raw)
        options = ["-i", str(work / "ssh-key"), "-o", "BatchMode=yes", "-o", "IdentitiesOnly=yes",
                   "-o", "StrictHostKeyChecking=yes", "-o", f"UserKnownHostsFile={work / 'host-keys'}",
                   "-o", "ConnectTimeout=12"]
        host = "root@" + DEPLOYMENT_TARGET
        ssh = ["ssh", "-T", "-p", port, *options, host]
        subprocess.run([*ssh, f"umask 077; test ! -e '{stage}' && install -d -m 0700 '{stage}'"],
                       capture_output=True, check=True, timeout=25)
        subprocess.run(["scp", "-P", port, *options, *(str(work / x) for x in payload), str(work / "sha256sums"),
                        f"{host}:{stage}/"], capture_output=True, check=True, timeout=55)
        claimed, success = False, False
        try:
            token = b""
            if mode == "apply":
                try:
                    answer = owner_call("claim_goal_release", ci_run_id=ci, run_id=run, target_sha=candidate,
                                    plan_sha256=sha(campaign), execution_plan_sha256=sha(plan),
                                    orders_enabled=False)
                    claimed = True
                except BaseException:
                    state = owner_call("get_goal_status")["approval"].get("goalActiveClaim") or {}
                    claimed = state.get("runId") == run
                    raise
                require(answer.get("candidateSha") == candidate and answer.get("runId") == run
                        and answer.get("ordersEnabled") is False and answer.get("signedPlanSha256") == sha(plan),
                        "Q102_OBSERVER_OWNER_TOKEN_IDENTITY_CHANGED")
                token = answer["token"].encode("ascii") + b"\n"
            cmd = shlex.join(["/usr/bin/python3", "-B", DRIVER, "--mode", mode,
                              "--candidate", candidate, "--run", run, "--ci", ci, "--campaign", sha(campaign)])
            names = " ".join(payload)
            result = subprocess.run([*ssh, f"cd '{stage}' && sha256sum --status -c sha256sums"
                                     f" && chmod 0400 {names} && exec {cmd}"],
                                    input=token, capture_output=True, timeout=730)
            if result.returncode:
                tag = result.stderr.decode(errors="replace").strip()
                raise RuntimeError(tag if re.fullmatch("[A-Z][A-Z0-9_]{3,110}", tag)
                                   else "Q102_OBSERVER_PROTECTED_ROOT_EXECUTION_FAILED")
            receipt = json.loads(result.stdout)
            expected = "Q102_OBSERVER_PREFLIGHT_PASS" if mode == "preflight" else "Q102_OBSERVER_VERIFIED"
            require(receipt.get("status") == expected and receipt.get("signedPositions") == receipt.get("signedStops") == 1
                    and receipt.get("ordersEnabled") is False
                    and all(type(receipt.get(key)) is int and receipt[key] == 0 for key in monitor.q102.COUNTS),
                    "Q102_OBSERVER_ROOT_RECEIPT_INVALID")
            print(json.dumps(receipt, sort_keys=True), flush=True)
            success = True
        finally:
            if claimed:
                owner_call("finish_goal_release", run_id=run, outcome="success" if success else "failure", final=False)


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        tag = str(error)
        print(tag if re.fullmatch("[A-Z][A-Z0-9_]{3,120}", tag) else type(error).__name__, file=sys.stderr)
        raise SystemExit(1)

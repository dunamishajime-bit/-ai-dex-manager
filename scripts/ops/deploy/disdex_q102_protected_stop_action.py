"""Dispatch the reviewed Q102 protected cutover from GitHub's protected environment."""
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import tempfile
import urllib.error
import urllib.request

from disdex_aster_capacity_joint_approval import BUNDLE_GOAL
from disdex_q102_protected_stop_cutover import PLAN, CANDIDATE, PATCH_SHA
from disdex_runner_scoped_order_enable import BUNDLE_SCOPE, DEPLOYMENT_TARGET, REPO, require

FILES = (
    "disdex_q102_protected_stop_cutover.py", "disdex_aster_capacity_account_lease.py",
    "disdex_aster_capacity_config_packet.py", "disdex_aster_capacity_joint_approval.py",
    "disdex_aster_capacity_recovery_files.py", "disdex_runner_scoped_order_enable.py",
    "disdex_stable4_pinned_boot_restore.py", "disdex_owner_approval.py", "disdex_deployment_contract.py",
)
PATCH_CI = {"51269347947": ".github/workflows/q102-cutover-readonly-ci.yml",
            "51269347939": ".github/workflows/disdex-stable4-dd30-integrated-prelive-ci.yml"}


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def github_ci(run, candidate, path):
    data = json.loads(subprocess.check_output(["gh", "api", f"repos/{REPO}/actions/runs/{run}"], timeout=25))
    require(data.get("status") == "completed" and data.get("conclusion") == "success"
            and data.get("head_sha") == candidate and data.get("path") == path,
            "Q102_PROTECTED_EXACT_CI_REQUIRED")


def bridge(action, **fields):
    data = json.dumps({"action": action, "goal_id": BUNDLE_GOAL, **fields}).encode()
    url = "https://" + DEPLOYMENT_TARGET + "/api/system/deploy-approval"
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json",
                                 "Authorization": "Bearer " + os.environ["BRIDGE"]}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=45) as r:
            response = json.load(r)
    except urllib.error.HTTPError as error:
        try:
            tag = json.loads(error.read(4096)).get("error", "")
        except (ValueError, AttributeError):
            tag = ""
        raise RuntimeError(tag if re.fullmatch(r"GOAL_[A-Z0-9_]{1,100}", str(tag))
                           else "Q102_PROTECTED_OWNER_BRIDGE_REJECTED") from None
    require(response.get("ok") is True, "Q102_PROTECTED_OWNER_BRIDGE_FAILED")
    return response


def main():
    env = os.environ
    mode, candidate, ci = (env[key] for key in ("MODE", "CANDIDATE", "CI"))
    run, control = env["GITHUB_RUN_ID"], env["GITHUB_SHA"]
    port = env.get("PORT") or "22"
    require(mode in ("preflight", "apply") and env["HOST"] == DEPLOYMENT_TARGET
            and all(re.fullmatch("[a-f0-9]{40}", item) for item in (candidate, control))
            and all(re.fullmatch("[0-9]{1,20}", item) for item in (run, ci))
            and port.isdecimal() and 0 < int(port) < 65536,
            "Q102_PROTECTED_WORKFLOW_ARGUMENTS_INVALID")
    require(subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip() == control
            and subprocess.check_output(["git", "-C", "candidate", "rev-parse", "HEAD"], text=True).strip() == candidate
            and subprocess.check_output(["git", "-C", "patch", "rev-parse", "HEAD"], text=True).strip() == CANDIDATE,
            "Q102_PROTECTED_WORKFLOW_SOURCE_CHANGED")
    github_ci(ci, candidate, ".github/workflows/disdex-owner-goal-candidate-ci.yml")
    for patch_ci, path in PATCH_CI.items():
        github_ci(patch_ci, CANDIDATE, path)
    execution = Path("candidate/docs/implementation/q102-protected-stop-cutover/plan.json").read_bytes()
    campaign = Path("candidate/docs/implementation/goal-campaigns", BUNDLE_GOAL + ".json").read_bytes()
    plan_hash, campaign_hash = sha(execution), sha(campaign)
    goal_plan = json.loads(campaign)
    require(json.loads(execution) == PLAN and goal_plan.get("executionPlanSha256") == plan_hash
            and goal_plan.get("scope") == BUNDLE_SCOPE and goal_plan.get("ordersEnabled") is True
            and goal_plan.get("runtimeSourceSha") == PLAN["runtimeSha"],
            "Q102_PROTECTED_WORKFLOW_PLAN_SCOPE_CHANGED")
    for name in (*FILES, "disdex_q102_protected_stop_action.py"):
        rel = "scripts/ops/deploy/" + name
        pinned = subprocess.check_output(["git", "-C", "candidate", "show", "HEAD:" + rel], timeout=20)
        require(pinned == Path(rel).read_bytes(), "Q102_PROTECTED_REVIEWED_CONTROLLER_CHANGED")
    patch = subprocess.check_output(["git", "-C", "patch", "show",
                                     "HEAD:lib/disdex-quality102-causal-v1-runner.ts"], timeout=20)
    require(sha(patch) == PATCH_SHA, "Q102_PROTECTED_WORKFLOW_PATCH_CHANGED")
    state = bridge("get_goal_status")["approval"]
    require(state.get("status") == "APPROVED" and not state.get("goalActiveClaim")
            and state.get("goal", {}).get("fingerprint") == goal_plan.get("goalFingerprint"),
            "Q102_PROTECTED_OWNER_GOAL_UNAVAILABLE")
    stage = f"/run/disdex-q102-protected-cutover/{run}"
    with tempfile.TemporaryDirectory(prefix="q102-protected-gate-") as directory:
        work = Path(directory)
        for name, key in (("ssh-key", "ROOT_KEY"), ("host-keys", "HOST_KEYS")):
            value = env[key].strip().replace("\r", "")
            require(value, "Q102_PROTECTED_WORKFLOW_CREDENTIAL_UNAVAILABLE")
            (work / name).write_text(value + "\n", encoding="utf-8")
            (work / name).chmod(0o600)
        payload = {name: (Path("scripts/ops/deploy") / name).read_bytes() for name in FILES}
        payload.update({"plan.json": execution, "runner.ts": patch})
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
        subprocess.run(["scp", "-P", port, *options, *(str(work / name) for name in payload),
                        str(work / "sha256sums"), f"{host}:{stage}/"], capture_output=True, check=True, timeout=55)
        claimed, success = False, False
        try:
            token = b""
            if mode == "apply":
                try:
                    answer = bridge("claim_goal_release", ci_run_id=ci, run_id=run, target_sha=candidate,
                                    plan_sha256=campaign_hash, execution_plan_sha256=plan_hash, orders_enabled=True)
                    claimed = True
                except BaseException:
                    current = bridge("get_goal_status")["approval"].get("goalActiveClaim") or {}
                    claimed = current.get("runId") == run
                    raise
                require(answer.get("candidateSha") == candidate and answer.get("runId") == run
                        and answer.get("ordersEnabled") is True and answer.get("signedPlanSha256") == plan_hash,
                        "Q102_PROTECTED_OWNER_TOKEN_IDENTITY_CHANGED")
                token = answer["token"].encode("ascii") + b"\n"
            cmd = shlex.join(["/usr/bin/python3", "-B", FILES[0], "--mode", mode, "--candidate", candidate,
                              "--run", run, "--ci", ci, "--campaign", campaign_hash])
            names = " ".join(payload)
            result = subprocess.run([*ssh, f"cd '{stage}' && sha256sum --status -c sha256sums"
                                     f" && chmod 0400 {names} && exec {cmd}"],
                                    input=token, capture_output=True, timeout=630)
            if result.returncode:
                error = result.stderr.decode(errors="replace").strip()
                raise RuntimeError(error if re.fullmatch("[A-Z][A-Z0-9_]{3,110}", error)
                                   else "Q102_PROTECTED_ROOT_EXECUTION_FAILED")
            record = json.loads(result.stdout)
            expected = "Q102_PROTECTED_PREFLIGHT_PASS" if mode == "preflight" else "Q102_PROTECTED_CUTOVER_PASS"
            require(record.get("status") == expected and record.get("signedPositions") == record.get("signedStops") == 1
                    and all(type(record.get(k)) is int and record[k] == 0
                            for k in ("ordersSent", "cancelsSent", "positionChangesSent")),
                    "Q102_PROTECTED_ROOT_RECEIPT_INVALID")
            print(json.dumps(record, sort_keys=True), flush=True)
            success = True
        finally:
            if claimed:
                bridge("finish_goal_release", run_id=run, outcome="success" if success else "failure", final=False)


if __name__ == "__main__":
    import sys
    try:
        main()
    except Exception as error:
        label = str(error)
        # Do not log the contents of an approval token or venue responses.
        print(label if re.fullmatch("[A-Z][A-Z0-9_]{3,120}", label) else type(error).__name__, file=sys.stderr)
        raise SystemExit(1)

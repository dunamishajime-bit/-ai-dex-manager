"""Protected Q102-peer V4 TIME37 reissue and restore from CI-reviewed source."""
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tempfile

from disdex_aster_capacity_joint_approval import BUNDLE_GOAL
from disdex_q102_protected_stop_action import FILES as Q102_FILES, bridge, github_ci, sha
from disdex_runner_scoped_order_enable import BUNDLE_SCOPE, DEPLOYMENT_TARGET, require
import disdex_v4_protected_q102_peer_recovery as v4


DRIVER = "disdex_v4_protected_q102_peer_recovery.py"
ACTION = "disdex_v4_protected_q102_peer_action.py"
iso = v4.iso
FILES = (*Q102_FILES, DRIVER, "disdex_v4_protected_q102_peer_isolation.py")
GOAL_WORKFLOW = ".github/workflows/disdex-owner-goal-candidate-ci.yml"
PLAN_DIR = "docs/implementation/v4-protected-q102-peer"


def main():
    env = os.environ
    mode, phase, candidate, ci = (env[x] for x in ("MODE", "PHASE", "CANDIDATE", "CI"))
    run, control = env["GITHUB_RUN_ID"], env["GITHUB_SHA"]
    port = env.get("PORT") or "22"
    require(mode in ("preflight", "apply") and phase in ("reissue", "restore", v4.ROUND_PHASE, v4.RECHECK, v4.RENEW, iso.V, iso.Q, iso.RV, iso.RQ)
            and env["HOST"] == DEPLOYMENT_TARGET
            and port.isdecimal() and 0 < int(port) < 65536
            and all(re.fullmatch("[a-f0-9]{40}", x) for x in (candidate, control))
            and all(re.fullmatch("[0-9]{1,20}", x) for x in (run, ci)), "V4_Q102_WORKFLOW_INPUT_INVALID")
    contract = v4.expected_plan(phase)
    rounding = phase == v4.ROUND_PHASE
    recheck = phase == v4.RECHECK
    patch_commit = contract["patchCandidateSha"]
    for cwd, expected in ((".", control), ("candidate", candidate), ("patch", patch_commit)):
        require(subprocess.check_output(["git", "-C", cwd, "rev-parse", "HEAD"],
                                        text=True).strip() == expected, "V4_Q102_CHECKOUT_CHANGED")
    github_ci(ci, candidate, GOAL_WORKFLOW)
    github_ci(v4.Q102_CUTOVER_RUN, "a108e954ef23cf0a052fa30ca1fca9c161b55475",
              ".github/workflows/disdex-q102-held-position-stop-cutover.yml")
    isolating = phase in (iso.V, iso.Q)
    renewing = phase in (v4.RENEW, iso.RV, iso.RQ)
    if phase in (iso.V, iso.Q, iso.RV, iso.RQ):
        github_ci("51462199508", iso.V_HEAD, ".github/workflows/disdex-stable4-dd30-integrated-prelive-ci.yml")
        github_ci("51462199388", iso.V_HEAD, ".github/workflows/disdex-stable4-live-dd-ci.yml")
        github_ci("51461185606", iso.Q_HEAD, ".github/workflows/disdex-stable4-dd30-integrated-prelive-ci.yml")
        github_ci("51461185609", iso.Q_HEAD, ".github/workflows/q102-cutover-readonly-ci.yml")
    if recheck or renewing or isolating:
        github_ci("51387456281", v4.RECHECK_CANDIDATE,
                  ".github/workflows/disdex-stable4-dd30-integrated-prelive-ci.yml")
        github_ci("51387456439", v4.RECHECK_CANDIDATE, ".github/workflows/disdex-stable4-live-dd-ci.yml")
    if not recheck and not isolating:
        github_ci("51352483482" if rounding else "51269774637", patch_commit,
              ".github/workflows/disdex-stable4-dd30-integrated-prelive-ci.yml")
        github_ci("51352483544" if rounding else "51269774630", patch_commit, ".github/workflows/disdex-stable4-live-dd-ci.yml")
    files = Path("candidate") / PLAN_DIR
    plan = (files / f"{phase}-plan.json").read_bytes()
    reissue = (files / "reissue-plan.json").read_bytes()
    campaign = Path("candidate/docs/implementation/goal-campaigns", BUNDLE_GOAL + ".json").read_bytes()
    descriptor = json.loads(campaign)
    order_scope = contract["ordersEnabled"]
    require(json.loads(plan) == contract and json.loads(reissue) == v4.expected_plan("reissue")
            and descriptor.get("runtimeSourceSha") == contract["runtimeSha"] and descriptor.get("scope") == BUNDLE_SCOPE
            and descriptor.get("executionPlanSha256") == sha(plan) and descriptor.get("ordersEnabled") is order_scope,
            "V4_Q102_WORKFLOW_PLAN_CHANGED")
    files_to_stage = FILES
    if renewing or isolating:
        github_ci("51353761855", "a7667943a8fc410bbc9652112f3bb9f7fd66b77d",
                  ".github/workflows/disdex-v4-protected-q102-peer-recovery.yml")
        files_to_stage += ("disdex_aster_capacity_cutover_preflight.py", "disdex_stable4_dd30_monitor_cutover.py")
    for name in (*files_to_stage, ACTION, "disdex_q102_protected_stop_action.py"):
        rel = "scripts/ops/deploy/" + name
        pinned = subprocess.check_output(["git", "-C", "candidate", "show", "HEAD:" + rel], timeout=20)
        require(pinned == Path(rel).read_bytes(), "V4_Q102_REVIEWED_CONTROLLER_CHANGED")
    patch_path = "lib/v12-v4-runner-engine.ts" if rounding or recheck else "scripts/v12-v4-production-runner.ts"
    if isolating:
        patch_path = "lib/v12-v4-runner-engine.ts" if phase == iso.V else "lib/disdex-quality102-causal-v1-runner.ts"
    patch = subprocess.check_output(["git", "-C", "patch", "show", "HEAD:" + patch_path], timeout=20)
    require(sha(patch) == contract["patchSha256"], "V4_Q102_WORKFLOW_PATCH_CHANGED")
    approval = bridge("get_goal_status")["approval"]
    require(approval.get("status") == "APPROVED" and not approval.get("goalActiveClaim")
            and approval.get("goal", {}).get("fingerprint") == descriptor.get("goalFingerprint"),
            "V4_Q102_WORKFLOW_OWNER_GOAL_UNAVAILABLE")
    stage = f"/run/disdex-v4-protected-q102-peer/{run}"
    with tempfile.TemporaryDirectory(prefix="v4-q102-protected-") as directory:
        work = Path(directory)
        for name, key in (("ssh-key", "ROOT_KEY"), ("host-keys", "HOST_KEYS")):
            secret = env[key].strip().replace("\r", "")
            require(secret, "V4_Q102_WORKFLOW_SSH_CREDENTIAL_UNAVAILABLE")
            (work / name).write_text(secret + "\n", encoding="utf-8")
            (work / name).chmod(0o600)
        payload = {name: (Path("scripts/ops/deploy") / name).read_bytes() for name in files_to_stage}
        payload.update({"plan.json": plan, "runner.ts": patch})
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
                    answer = bridge("claim_goal_release", ci_run_id=ci, run_id=run, target_sha=candidate,
                                    plan_sha256=sha(campaign), execution_plan_sha256=sha(plan),
                                    orders_enabled=order_scope)
                    claimed = True
                except BaseException:
                    state = bridge("get_goal_status")["approval"].get("goalActiveClaim") or {}
                    claimed = state.get("runId") == run
                    raise
                require(answer.get("candidateSha") == candidate and answer.get("runId") == run
                        and answer.get("ordersEnabled") is order_scope and answer.get("signedPlanSha256") == sha(plan),
                        "V4_Q102_OWNER_TOKEN_IDENTITY_CHANGED")
                token = answer["token"].encode("ascii") + b"\n"
            cmd = shlex.join(["/usr/bin/python3", "-B", DRIVER, "--mode", mode, "--phase", phase,
                              "--candidate", candidate, "--run", run, "--ci", ci, "--campaign", sha(campaign),
                              "--reissue-plan", sha(reissue)])
            names = " ".join(payload)
            result = subprocess.run([*ssh, f"cd '{stage}' && sha256sum --status -c sha256sums"
                                     f" && chmod 0400 {names} && exec {cmd}"],
                                    input=token, capture_output=True, timeout=730)
            if result.returncode:
                tag = result.stderr.decode(errors="replace").strip()
                raise RuntimeError(tag if re.fullmatch("[A-Z][A-Z0-9_]{3,110}", tag)
                                   else "V4_Q102_PROTECTED_ROOT_EXECUTION_FAILED")
            receipt = json.loads(result.stdout)
            expected = "V4_Q102_PROTECTED_PREFLIGHT_PASS" if mode == "preflight" else (
                "V4_Q102_TIME37_REISSUED" if phase == "reissue" else "V4_Q102_RESTORE_CYCLES_PASS")
            if renewing:
                expected = "V4_Q102_RENEW_READY" if mode == "preflight" else "V4_Q102_TIME37_RENEWED"
                require(receipt.get("ordersEnabled") is False and receipt.get("pid", 0) > 0
                        and (mode == "preflight" or receipt["expiresAt"] > receipt["previousExpiresAt"]),
                        "V4_Q102_RENEW_RECEIPT_INVALID")
            require(receipt.get("phase") == phase and receipt.get("status") == expected
                    and all(type(receipt.get(k)) is int and receipt[k] == 0 for k in v4.q102.COUNTS),
                    "V4_Q102_PROTECTED_ROOT_RECEIPT_INVALID")
            print(json.dumps(receipt, sort_keys=True), flush=True)
            success = True
        finally:
            if claimed:
                bridge("finish_goal_release", run_id=run, outcome="success" if success else "failure", final=False)


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        tag = str(error)
        print(tag if re.fullmatch("[A-Z][A-Z0-9_]{3,120}", tag) else type(error).__name__, file=sys.stderr)
        raise SystemExit(1)

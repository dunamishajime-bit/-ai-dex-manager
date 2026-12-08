"""Protected GitHub transport for the one seven-runner Root transaction."""
import hashlib
import json
import os
from pathlib import Path
import re
import selectors
import shlex
import subprocess
import tempfile
import time
import urllib.request
import urllib.error


REPO = "dunamishajime-bit/-ai-dex-manager"
GOALS = ("5b5c4f17-c6ea-4d3d-9c66-69c4986b6a89", "fad5580d-30b1-454d-a750-57cc61d1622b")
HOST = "professional-dismanager.net"
PLAN = "aster-capacity-joint-cutover-v1.json"


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def bridge_failure_reason(error):
    """Keep fixed server diagnostic codes; never expose a response or token."""
    fallback = "CAPACITY_BRIDGE_HTTP_" + str(error.code)
    try:
        payload = json.loads(error.read(8192))
    except (ValueError, OSError):
        return fallback
    code = payload.get("error") if isinstance(payload, dict) else None
    if isinstance(code, str) and re.fullmatch(r"(?:GOAL|APPROVAL_STORE)_[A-Z0-9_]{1,90}", code):
        return "CAPACITY_BRIDGE_" + code
    return fallback


def main():
    env = os.environ
    require((env["GITHUB_REPOSITORY"], env["GITHUB_REF"], env["GITHUB_ACTOR"], env["GITHUB_EVENT_NAME"]) ==
            (REPO, "refs/heads/master", "dunamishajime-bit", "workflow_dispatch"),
            "CAPACITY_PROTECTED_WORKFLOW_REQUIRED")
    candidate, run, ci = env["CANDIDATE"], env["GITHUB_RUN_ID"], env["CI_RUN"]
    require(re.fullmatch("[a-f0-9]{40}", candidate)
            and all(re.fullmatch("[0-9]{1,20}", v) for v in (run, ci, env["SIX_RUN"], env["HYPE_RUN"]))
            and env['MODE'] in ('preflight', 'execute', 'recover-dependency')
            and (env['MODE'] == 'recover-dependency' and env['V4_PROOF'] == ''
                 or env['MODE'] != 'recover-dependency' and re.fullmatch('[a-f0-9]{32}', env['V4_PROOF']))
            and env["HOST"] == HOST, "CAPACITY_WORKFLOW_IDENTITY_INVALID")
    require(subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip() == candidate,
            "CAPACITY_CONTROL_SHA_MISMATCH")
    deploy = Path("scripts/ops/deploy")
    plan_path = Path("docs/implementation") / PLAN
    raw = plan_path.read_bytes()
    plan = json.loads(raw)
    sha = lambda path: hashlib.sha256(path.read_bytes()).hexdigest()
    plan_digest = sha(plan_path)
    campaigns = {goal: Path("docs/implementation/goal-campaigns") / (goal + ".json") for goal in GOALS}
    for path in campaigns.values():
        require(json.loads(path.read_bytes())["executionPlanSha256"] == plan_digest, "CAPACITY_CAMPAIGN_PLAN_MISMATCH")
    for name, digest in plan["executorsSha256"].items():
        require(Path(name).name == name and sha(deploy / name) == digest, "CAPACITY_EXECUTOR_CONTENT_CHANGED")
    claimed = set()

    def bridge(goal, action, **body):
        request = urllib.request.Request("https://" + HOST + "/api/system/deploy-approval",
            data=json.dumps({"action": action, "goal_id": goal, **body}).encode(),
            headers={"Content-Type": "application/json", "Authorization": "Bearer " + env["BRIDGE"]}, method="POST")
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                value = json.load(response)
        except urllib.error.HTTPError as error:
            raise ValueError(bridge_failure_reason(error)) from None
        require(value.get("ok") is True, "CAPACITY_APPROVAL_BRIDGE_FAILED")
        return value

    def claim():
        tokens = {}
        for goal in GOALS:
            try:
                result = bridge(goal, "claim_goal_release", ci_run_id=ci, target_sha=candidate,
                                plan_sha256=sha(campaigns[goal]), execution_plan_sha256=plan_digest,
                                run_id=run, orders_enabled=True)
                claimed.add(goal)
            except Exception:
                current = bridge(goal, "get_goal_status")["approval"].get("goalActiveClaim") or {}
                if current.get("runId") == run:
                    claimed.add(goal)
                raise
            require(result.get("candidateSha") == candidate and result.get("runId") == run
                    and result.get("signedPlanSha256") == plan_digest and result.get("ordersEnabled") is True,
                    "CAPACITY_SIGNED_IDENTITY_MISMATCH")
            token = result["token"]
            require(isinstance(token, str) and re.fullmatch("[A-Za-z0-9+/]{1,16382}={0,2}", token),
                    "CAPACITY_SIGNED_TOKEN_INVALID")
            tokens[goal] = token
        return json.dumps(tokens).encode() + b"\n"

    with tempfile.TemporaryDirectory(prefix="disdex-joint-root-") as temporary:
        work = Path(temporary)
        for name, value in (("key", env.pop("KEY")), ("hosts", env.pop("KNOWN_HOSTS"))):
            path = work / name
            path.write_text(value + "\n", encoding="ascii")
            path.chmod(0o600)
        port = env.get("PORT") or "22"
        require(re.fullmatch("[0-9]{1,5}", port), "CAPACITY_SSH_PORT_INVALID")
        options = ["-i", str(work / "key"), "-o", "IdentitiesOnly=yes", "-o", "BatchMode=yes",
                   "-o", "StrictHostKeyChecking=yes", "-o", "UserKnownHostsFile=" + str(work / "hosts"),
                   "-o", "ConnectTimeout=12"]
        target = "root@" + HOST
        ssh = ["ssh", "-T", "-p", port, *options, target]
        directory = subprocess.check_output([*ssh, "mktemp -d /tmp/disdex-capacity-root.XXXXXXXX"], text=True).strip()
        require(re.fullmatch("/tmp/disdex-capacity-root.[A-Za-z0-9]{8}", directory), "CAPACITY_REMOTE_PATH_INVALID")
        files = [deploy / name for name in plan["executorsSha256"]]
        files += [deploy / "stable4-aster-capacity-cutover-inputs-20261208.json",
                  Path("docs/implementation/aster-capacity-permits-v1.json"), plan_path, *campaigns.values()]
        require(len({path.name for path in files}) == len(files), "CAPACITY_REMOTE_FILE_COLLISION")
        process = None
        result, complete = None, False
        try:
            subprocess.run(["scp", "-q", "-P", port, *options, *map(str, files), target + ":" + directory + "/"],
                           check=True, timeout=80)
            subprocess.run([*ssh, shlex.join(["chmod", "0444", *(directory + "/" + f.name for f in files)])],
                           check=True, timeout=30)
            tokens = claim()
            command = ["python3", "-B", directory + "/disdex_aster_capacity_root.py", "--mode", env["MODE"],
                       "--candidate", candidate, "--run", run, "--ci", ci, "--six-run", env["SIX_RUN"],
                       "--hype-run", env["HYPE_RUN"], "--v4-proof", env["V4_PROOF"],
                       "--inputs", "stable4-aster-capacity-cutover-inputs-20261208.json",
                       "--bundle", "aster-capacity-permits-v1.json", "--plan", PLAN]
            process = subprocess.Popen([*ssh, shlex.join(command)], stdin=subprocess.PIPE,
                                       stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0)
            process.stdin.write(tokens)
            buffer = b""
            deadline = time.monotonic() + 4600
            with selectors.DefaultSelector() as selector:
                selector.register(process.stdout, selectors.EVENT_READ)
                while time.monotonic() < deadline:
                    if not selector.select(30):
                        require(process.poll() is None, "CAPACITY_REMOTE_EXIT_WITHOUT_RECEIPT")
                        continue
                    chunk = os.read(process.stdout.fileno(), 16384)
                    if not chunk:
                        break
                    buffer += chunk
                    require(len(buffer) <= 262144, "CAPACITY_ROOT_RECEIPT_TOO_LARGE")
                    while b"\n" in buffer:
                        line, buffer = buffer.split(b"\n", 1)
                        record = json.loads(line)
                        require(isinstance(record, dict) and isinstance(record.get("phase"), str),
                                "CAPACITY_ROOT_RECEIPT_INVALID")
                        print(json.dumps(record), flush=True)
                        phase = record["phase"]
                        if phase == "READY_FOR_FRESH_JOINT_SIGNATURES":
                            process.stdin.write(claim())
                        if phase == "JOINT_ROOT_EXECUTION_RESULT":
                            result = record
                        if phase == "JOINT_ROOT_PREFLIGHT_PASS" and env["MODE"] == "preflight":
                            complete = True
            require(process.wait(timeout=60) == 0, "CAPACITY_ROOT_TRANSACTION_FAILED")
            if env["MODE"] == "execute":
                complete = result is not None and result["status"] == "CAPACITY_JOINT_AUTHORITY_COMMITTED"
            if env['MODE'] == 'recover-dependency':
                complete = result is not None and result['status'] == 'CAPACITY_UNUSED_DEPENDENCY_RECOVERED'
            require(complete, "CAPACITY_ROOT_NEEDS_RECONCILIATION")
        finally:
            if process is not None and process.poll() is None:
                # Closing stdin causes a pending final signature request to
                # fail closed. Keep all Root files for incident recovery.
                process.stdin.close()
                process.wait(timeout=120)
            for goal in claimed:
                bridge(goal, "finish_goal_release", run_id=run, outcome="success" if complete else "failure",
                       final=False)
            if complete:
                subprocess.run([*ssh, shlex.join(["rm", "-f", "--", *(directory + "/" + p.name for p in files)])],
                               check=True, timeout=30)
                subprocess.run([*ssh, shlex.join(["rmdir", "--", directory])], check=True, timeout=30)


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        reason = str(error)
        raise SystemExit(reason if re.fullmatch("CAPACITY_[A-Z_0-9]+", reason) else "CAPACITY_PROTECTED_ACTION_FAILED")

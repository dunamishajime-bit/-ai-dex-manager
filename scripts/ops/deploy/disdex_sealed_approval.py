"""Relay a purpose-bound approval. Private inputs and receipts stay on the host."""
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import tempfile

import hashlib
import urllib.request

BUNDLE_GOAL = "5b5c4f17-c6ea-4d3d-9c66-69c4986b6a89"
DEPLOYMENT_TARGET = "professional-dismanager.net"
REPO = "dunamishajime-bit/-ai-dex-manager"


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def bridge(action, **fields):
    body = json.dumps(dict(action=action, goal_id=BUNDLE_GOAL, **fields)).encode()
    req = urllib.request.Request("https://" + DEPLOYMENT_TARGET + "/api/system/deploy-approval",
                                 data=body, headers={"Content-Type": "application/json",
                                                     "Authorization": "Bearer " + os.environ["BRIDGE"]})
    with urllib.request.build_opener(NoRedirect).open(req, timeout=45) as response:
        result = json.load(response)
    check(result.get("ok") is True)
    return result


def github_ci(run, candidate, path):
    data = json.loads(subprocess.check_output(["gh", "api", f"repos/{REPO}/actions/runs/{run}"], timeout=25))
    check(data["repository"]["full_name"] == REPO and data["head_sha"] == candidate
          and data["head_branch"] == "master" and data["event"] == "workflow_dispatch"
          and data["path"] == path and data["status"] == "completed" and data["conclusion"] == "success")


WORKFLOW = ".github/workflows/disdex-owner-goal-candidate-ci.yml"
BOOT = r"""
import hashlib, json, os, pathlib, re, stat, sys
mode, plan, run, ci, candidate, campaign = sys.argv[1:]
base = pathlib.Path("/var/lib/disdex/unified-deploy/sealed-releases")
folder = base / plan
def check(ok):
    if not ok:
        sys.exit(1)
for path in (base, folder):
    s = path.lstat()
    check(path.resolve() == path and stat.S_ISDIR(s.st_mode) and s.st_uid == 0 and stat.S_IMODE(s.st_mode) == 0o700)
def read(name):
    with os.fdopen(os.open(folder/name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as f:
        s = os.fstat(f.fileno())
        check(stat.S_ISREG(s.st_mode) and s.st_uid == s.st_gid == 0 and s.st_nlink == 1
              and stat.S_IMODE(s.st_mode) == 0o400 and 0 < s.st_size <= 4000000)
        return f.read()
raw = read("plan.json")
check(hashlib.sha256(raw).hexdigest() == plan)
packet = json.loads(raw)
files = packet["files"]
check(packet["schema"] == "disdex-sealed-release/v1" and packet["preserveAuthority"] is True
      and type(files) is dict and 1 <= len(files) <= 64 and "controller.py" in files
      and "plan.json" not in files and {p.name for p in folder.iterdir()} == set(files) | {"plan.json"})
for name, digest in files.items():
    check(re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,119}", name)
          and hashlib.sha256(read(name)).hexdigest() == digest)
os.execve("/usr/bin/python3", ["/usr/bin/python3","-E","-s","-B",str(folder/"controller.py"),*sys.argv[1:]],
          {"PATH":"/usr/bin:/bin","LANG":"C.UTF-8"})
"""
GUARDS = {"failClosed", "signedVenueReconciliation", "protectExistingStops",
          "noTestOrders", "enforceSharedRisk", "rollbackOnFailure"}


def check(ok):
    if not ok:
        raise ValueError("rejected")


def validate(doc, plan, goal):
    check(doc.get("schema") == "disdex-owner-purpose-release/v1"
          and doc.get("sourceBinding") == "GITHUB_RUN_HEAD_SHA"
          and doc.get("sealedRelease") is True
          and doc.get("kind") == "RESTORE_RUNNER_LIVE"
          and doc.get("scope") == "STABLE4_SCOPED_RUNNERS"
          and doc.get("operation") == "STABLE4_RUNNERS_SCOPED_ORDER_ENABLE_BUNDLE"
          and doc.get("subject") == doc["scope"]
          and doc.get("target") == DEPLOYMENT_TARGET
          and doc.get("ordersEnabled") is True
          and doc.get("executionPlanSha256") == plan
          and all(doc["safeguards"].get(k) is True for k in GUARDS)
          and goal.get("status") == "APPROVED" and not goal.get("goalActiveClaim")
          and goal["goal"]["fingerprint"] == doc["goalFingerprint"])


def receipt(raw, mode, plan, run):
    r = json.loads(raw)
    check(r.get("status") == {"preflight": "PREFLIGHT_PASS", "apply": "APPLY_PASS"}[mode]
          and r.get("planSha256") == plan and r.get("runId") == run
          and r.get("authorityUnchanged") is True and r.get("protectionsVerified") is True
          and all(type(r.get(k)) is int and r[k] == 0
                  for k in ("ordersSent", "cancelsSent", "positionChangesSent")))


def dispatch(ssh, mode, plan, run, ci, candidate, campaign):
    claimed = passed = False
    try:
        token = b""
        if mode == "apply":
            try:
                grant = bridge("claim_goal_release", ci_run_id=ci, run_id=run, target_sha=candidate,
                               plan_sha256=campaign, execution_plan_sha256=plan, orders_enabled=True)
                claimed = True
            except Exception:
                claim = bridge("get_goal_status")["approval"].get("goalActiveClaim") or {}
                claimed = claim.get("runId") == run
                raise
            check(grant.get("candidateSha") == candidate and grant.get("runId") == run
                  and grant.get("ordersEnabled") is True and grant.get("signedPlanSha256") == plan)
            token = grant["token"].encode("ascii") + b"\n"
        cmd = shlex.join(["/usr/bin/python3", "-I", "-B", "-c", BOOT, mode, plan, run, ci, candidate, campaign])
        result = subprocess.run([*ssh, cmd], input=token, capture_output=True, timeout=800, check=True)
        receipt(result.stdout, mode, plan, run)
        passed = True
    finally:
        if claimed:
            bridge("finish_goal_release", run_id=run, outcome="success" if passed else "failure", final=False)


def main():
    e = os.environ
    mode, plan, ci, candidate, run = (e[k] for k in ("MODE", "PLAN", "CI_RUN", "GITHUB_SHA", "GITHUB_RUN_ID"))
    port = e.get("PORT") or "22"
    check(mode in ("preflight", "apply") and e["HOST"] == DEPLOYMENT_TARGET
          and re.fullmatch("[0-9a-f]{64}", plan) and re.fullmatch("[0-9a-f]{40}", candidate)
          and all(re.fullmatch("[1-9][0-9]{0,19}", x) for x in (ci, run, port)) and int(port) <= 65535)
    check(subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip() == candidate)
    check(subprocess.check_output(["gh", "api", f"repos/{REPO}/commits/master", "--jq", ".sha"],
                                  text=True, timeout=25).strip() == candidate)
    github_ci(ci, candidate, WORKFLOW)
    raw = Path("docs/implementation/goal-campaigns", BUNDLE_GOAL + ".json").read_bytes()
    validate(json.loads(raw), plan, bridge("get_goal_status")["approval"])
    with tempfile.TemporaryDirectory() as folder:
        for name in ("ROOT_KEY", "HOST_KEYS"):
            value = e[name].strip().replace("\r", "")
            check(value)
            file = Path(folder, name)
            file.write_text(value + "\n", encoding="utf8")
            file.chmod(0o600)
        ssh = ["ssh", "-T", "-i", folder + "/ROOT_KEY", "-p", port, "-o", "BatchMode=yes",
               "-o", "IdentitiesOnly=yes", "-o", "StrictHostKeyChecking=yes",
               "-o", "UserKnownHostsFile=" + folder + "/HOST_KEYS", "-o", "ConnectTimeout=12",
               "root@" + DEPLOYMENT_TARGET]
        dispatch(ssh, mode, plan, run, ci, candidate, sha(raw))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        raise SystemExit("SEALED_RELEASE_NOT_CONFIRMED") from None
    print("SEALED_RELEASE_RECEIPT_VERIFIED")

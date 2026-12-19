"""Protected GitHub Actions transport for the V4 certificate-only Root command."""
from __future__ import annotations

import base64
import hashlib
import json
import os
from pathlib import Path
import re
import selectors
import shlex
import subprocess
import sys
import tempfile
import time
from urllib.error import HTTPError
import urllib.request


REPO = "dunamishajime-bit/-ai-dex-manager"
HOST = "professional-dismanager.net"
SCOPE = "STABLE4_SCOPED_RUNNERS"
OPERATION = "STABLE4_RUNNERS_SCOPED_ORDER_ENABLE_BUNDLE"
V4_OPERATION = "V12_V4_SCOPED_ORDER_ENABLE"
V4_ISSUER_SHA = "37c8df22e03d225b364b368ab7a596615f7689cd"
V4_ISSUER_CI = "47735361248"
ISOLATED_ISSUER_SHA = "a3a5f8b9c98c7c73eba7791640680dd40b4d025d"
ISOLATED_ISSUER_CI = "49091183135"
PEER_REVIEW_ISSUANCE_CONTROL = "5ae12c1d68fbfd499483a4bb360d2eaa7a327dfe"
PEER_REVIEW_RUNTIME = "9a9987e6c855a942212d82c1f5715346da8efb9a"
PEER_REVIEW_ISSUER_SHA = "dd1e807bb8c6cdaf8c8c9b282f0e939962a23243"
PEER_REVIEW_ISSUER_CI = "49158438227"
API_WAIT_ISSUANCE_CONTROL = "4bda0946fb57d0e50dd8e4619d442c8ce388963e"
API_WAIT_RUNTIME = "8d871a78f3c1632678d833653d3d91b9283b8ce2"
IDLE_STALE_ISSUANCE_CONTROL = "aedab350dc4f23585518c38da40c8cfad049fe05"
IDLE_STALE_RUNTIME = "e827bea3f1865967e3871e321a4c3c6b4e60cf37"
IDLE_STALE_ISSUER_SHA = "3233d05d4c5f7a0fb5d686c7049852c5dc2bfee5"
IDLE_STALE_ISSUER_CI = "49479962117"
ENTRY_HOLD_ISSUANCE_CONTROL = "c682e958e4a4cd82365f4e3a01e421291466b005"
ENTRY_HOLD_RUNTIME = "19a179afc7a882acf0d5fa12cf296520682a03bb"
ENTRY_ROUNDTRIP_ISSUANCE_CONTROL = "756bf6dd72da0337cb4b01530a7402db239cc319"
ENTRY_ROUNDTRIP_RUNTIME = "24d3bd0ccc739e02a01a1e9c1794aed7f77c1572"
ENTRY_ROUNDTRIP_ISSUER_SHA = "418298af2dd9cde96142d98bf34d2edb98022d82"
ENTRY_ROUNDTRIP_ISSUER_CI = "50498552414"
V4_ISSUER_PACKAGE = "disdex-v4-scoped-hold-preflight.cjs"
V4_SCOPED_MODES = {"scoped-preflight": "preflight", "scoped-publish": "publish",
                   "scoped-retire": "retire-superseded-refresh", "scoped-arm-refresh": "arm-refresh",
                   "scoped-normalize": "normalize"}
ROOT_TX = "/var/lib/disdex/unified-deploy/v4-scoped-hold/transactions"
CANDIDATE_WORKFLOW = ".github/workflows/disdex-owner-goal-candidate-ci.yml"
PROOF_FILES = ("plan.json", "bundle-plan.json", "route-source-parity.json", "v4-execution-tests.json")
BIND_FILES = ("disdex_v4_companion_dd.py", "disdex_stable4_live_dd_prepare.py",
              "disdex_owner_approval.py", "disdex_deployment_contract.py")
MONITOR_FILES = BIND_FILES + ("disdex_v4_companion_monitor.py", "disdex_stable4_dd30_monitor_cutover.py",
                             "disdex_runner_scoped_order_enable.py")
METADATA_FILES = BIND_FILES + ("disdex_v4_release_metadata.py", "disdex_stable4_dd30_monitor_cutover.py")
ISOLATED_FILES = ("disdex_v4_isolated_certification_session.py", "disdex_owner_approval.py",
                  "disdex_deployment_contract.py")


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def check(text, pattern, reason):
    require(isinstance(text, str) and re.fullmatch(pattern, text), reason)
    return text


def hash_bytes(data):
    return hashlib.sha256(data).hexdigest()


def issuer_identity(mode, control, runtime):
    if mode != "isolated-prepare":
        return V4_ISSUER_CI, V4_ISSUER_SHA
    if control == ENTRY_ROUNDTRIP_ISSUANCE_CONTROL or runtime == ENTRY_ROUNDTRIP_RUNTIME:
        require(control == ENTRY_ROUNDTRIP_ISSUANCE_CONTROL and runtime == ENTRY_ROUNDTRIP_RUNTIME,
                "V4_ENTRY_ROUNDTRIP_ISSUANCE_IDENTITY_MISMATCH")
        return ENTRY_ROUNDTRIP_ISSUER_CI, ENTRY_ROUNDTRIP_ISSUER_SHA
    if control == ENTRY_HOLD_ISSUANCE_CONTROL or runtime == ENTRY_HOLD_RUNTIME:
        require(control == ENTRY_HOLD_ISSUANCE_CONTROL and runtime == ENTRY_HOLD_RUNTIME,
                "V4_ENTRY_HOLD_ISSUANCE_IDENTITY_MISMATCH")
        return IDLE_STALE_ISSUER_CI, IDLE_STALE_ISSUER_SHA
    if control == IDLE_STALE_ISSUANCE_CONTROL or runtime == IDLE_STALE_RUNTIME:
        require(control == IDLE_STALE_ISSUANCE_CONTROL and runtime == IDLE_STALE_RUNTIME,
                "V4_IDLE_STALE_ISSUANCE_IDENTITY_MISMATCH")
        return IDLE_STALE_ISSUER_CI, IDLE_STALE_ISSUER_SHA
    if control == API_WAIT_ISSUANCE_CONTROL or runtime == API_WAIT_RUNTIME:
        require(control == API_WAIT_ISSUANCE_CONTROL and runtime == API_WAIT_RUNTIME,
                "V4_API_WAIT_ISSUANCE_IDENTITY_MISMATCH")
        return PEER_REVIEW_ISSUER_CI, PEER_REVIEW_ISSUER_SHA
    if control == PEER_REVIEW_ISSUANCE_CONTROL or runtime == PEER_REVIEW_RUNTIME:
        require(control == PEER_REVIEW_ISSUANCE_CONTROL and runtime == PEER_REVIEW_RUNTIME,
                "V4_PEER_REVIEW_ISSUANCE_IDENTITY_MISMATCH")
        return PEER_REVIEW_ISSUER_CI, PEER_REVIEW_ISSUER_SHA
    return ISOLATED_ISSUER_CI, ISOLATED_ISSUER_SHA


def read_regular(path):
    require(path.is_file() and not path.is_symlink() and path.resolve() == path, "UNTRUSTED_PLAN_FILE")
    require(0 < path.stat().st_size <= 262144, "INVALID_PLAN_FILE_SIZE")
    return path.read_bytes()


def is_monitor_binding_goal(mode, goal):
    return (mode in ("bind-dd", "prepare-monitor") and goal.get("kind") == "RESTORE_RUNNER_LIVE"
            and goal.get("operation") == "ALL_RUNNERS_LIVE_RESTORE"
            and goal.get("scope") == goal.get("subject") == "FULL_PROJECT"
            and goal.get("ordersEnabled") is False)


def is_v4_individual_goal(mode, goal, orders_enabled):
    return (mode in V4_SCOPED_MODES and goal.get("kind") == "RESTORE_RUNNER_LIVE"
            and goal.get("operation") == V4_OPERATION and goal.get("scope") == goal.get("subject") == "V12_V4"
            and goal.get("ordersEnabled") is orders_enabled)


def load_campaign(candidate, control_sha, goal_id, mode):
    head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=candidate, text=True).strip()
    require(head == control_sha, "CONTROL_CANDIDATE_SHA_MISMATCH")
    goal_bytes = read_regular(candidate / "docs" / "implementation" / "goal-campaigns" / (goal_id + ".json"))
    if mode == "scoped-normalize":
        from disdex_v4_release_metadata import load_plan
        raw = read_regular(candidate / "docs" / "implementation" / "v4-release-metadata" / (goal_id + ".json"))
        plan = load_plan(raw)
        goal = json.loads(goal_bytes)
        execution_digest = hash_bytes(raw)
        require(is_v4_individual_goal(mode, goal, False) and goal.get("executionPlanSha256") == execution_digest
                and goal.get("runtimeSourceSha") == plan["sourceSha"], "V4_METADATA_CAMPAIGN_MISMATCH")
        return plan["sourceSha"], hash_bytes(goal_bytes), execution_digest, {"plan.json": raw}
    directory = candidate / "docs" / "implementation" / "v4-scoped-certification" / goal_id
    files = {name: read_regular(directory / name) for name in PROOF_FILES}
    plan = json.loads(files["plan.json"])
    runtime = check(plan.get("sourceSha"), r"[a-f0-9]{40}", "RUNTIME_SHA_INVALID")
    require(plan.get("ordersEnabled") is False and plan.get("schema") in (
        "disdex-v4-scoped-hold-issuance-plan/v1", "disdex-v4-scoped-hold-issuance-plan/v2",
        "disdex-v4-scoped-hold-issuance-plan/v3"), "NOT_A_CERTIFICATE_ONLY_PLAN")
    require((mode in V4_SCOPED_MODES) == plan["schema"].endswith("/v3"), "V4_ISSUER_PLAN_SCOPE_MISMATCH")
    require(mode != "publish" or plan["schema"].endswith("/v2"), "SIGNED_PREDECESSORS_REQUIRED")
    if mode == "isolated-prepare":
        require(plan["schema"].endswith("/v2") and isinstance(plan.get("previousSha256"), dict)
                and all(value is None for value in plan["previousSha256"].values())
                and json.loads(files["bundle-plan.json"]).get("preparationOnly") is True,
                "V4_ISOLATED_PLAN_REQUIRED")
    require((mode == "prepare-monitor") == ("monitorPreparation" in plan), "V4_MONITOR_PLAN_MODE_MISMATCH")
    binding = plan.get("scopedHold", {})
    require(binding.get("bundlePlanSha256") == hash_bytes(files["bundle-plan.json"]), "BUNDLE_CONTENT_DIGEST_MISMATCH")
    static = plan.get("staticEvidenceSha256", {})
    require(static.get("routeSourceParity") == hash_bytes(files["route-source-parity.json"])
            and static.get("v4ExecutionTests") == hash_bytes(files["v4-execution-tests.json"]), "STATIC_CONTENT_DIGEST_MISMATCH")
    goal = json.loads(goal_bytes)
    execution_digest = hash_bytes(files["plan.json"])
    require(goal.get("ordersEnabled") is False
            and ((mode not in V4_SCOPED_MODES and mode != "prepare-monitor"
                  and goal.get("operation") == OPERATION and goal.get("scope") == SCOPE)
                 or is_monitor_binding_goal(mode, goal) or is_v4_individual_goal(mode, goal, False))
            and goal.get("executionPlanSha256") == execution_digest, "OWNER_GOAL_PLAN_MISMATCH")
    require((mode not in ("bind-dd", "prepare-monitor") and mode not in V4_SCOPED_MODES)
            or goal.get("runtimeSourceSha") == runtime,
            "V4_DD_CAMPAIGN_SHA_MISMATCH")
    return runtime, hash_bytes(goal_bytes), execution_digest, files


def api_json(url, token, body=None):
    headers = {"Authorization": "Bearer " + token, "Accept": "application/json"}
    data = None if body is None else json.dumps(body).encode()
    if data is not None:
        headers["Content-Type"] = "application/json"
    with urllib.request.urlopen(urllib.request.Request(url, data=data, headers=headers), timeout=45) as response:
        return json.loads(response.read(524289))


def verify_runtime_ci(token, run_id, runtime):
    root = f"https://api.github.com/repos/{REPO}"
    run = api_json(f"{root}/actions/runs/{run_id}", token)
    require(run.get("head_sha") == runtime and run.get("event") == "workflow_dispatch"
            and run.get("status") == "completed" and run.get("conclusion") == "success"
            and run.get("repository", {}).get("full_name") == REPO
            and type(run.get("workflow_id")) is int, "EXACT_RUNTIME_CI_REQUIRED")
    workflow = api_json(f"{root}/actions/workflows/{run['workflow_id']}", token)
    require(workflow.get("path") == CANDIDATE_WORKFLOW and workflow.get("state") == "active", "RUNTIME_CI_WORKFLOW_UNTRUSTED")
    master = api_json(f"{root}/contents/{CANDIDATE_WORKFLOW}?ref=master", token)
    candidate = api_json(f"{root}/contents/{CANDIDATE_WORKFLOW}?ref={runtime}", token)
    require(master.get("type") == candidate.get("type") == "file" and master.get("sha")
            and master["sha"] == candidate.get("sha"), "RUNTIME_CI_WORKFLOW_MODIFIED")


STAGE_REMOTE = """import base64, json, os, stat, sys
from pathlib import Path
packet = Path(sys.argv[1])
for directory in (packet.parent.parent, packet.parent):
    directory.mkdir(mode=0o700, exist_ok=True)
    s = directory.lstat()
    if not stat.S_ISDIR(s.st_mode) or s.st_uid != 0 or s.st_mode & 0o077 or directory.resolve() != directory:
        raise SystemExit('ROOT_PACKET_DIRECTORY_UNTRUSTED')
packet.mkdir(mode=0o700)
files = json.load(sys.stdin)
proofs = {'plan.json','bundle-plan.json','route-source-parity.json','v4-execution-tests.json'}
binder = {'disdex_v4_companion_dd.py','disdex_stable4_live_dd_prepare.py','disdex_owner_approval.py','disdex_deployment_contract.py'}
monitor = binder | {'disdex_v4_companion_monitor.py','disdex_stable4_dd30_monitor_cutover.py','disdex_runner_scoped_order_enable.py'}
metadata = {'plan.json','disdex_v4_release_metadata.py','disdex_stable4_dd30_monitor_cutover.py'} | binder
isolated = proofs | {'disdex-v4-scoped-hold-preflight.cjs','disdex_v4_isolated_certification_session.py',
                     'disdex_owner_approval.py','disdex_deployment_contract.py'}
if set(files) not in (proofs, proofs | binder, proofs | monitor, proofs | {'disdex-v4-scoped-hold-preflight.cjs'}, metadata, isolated):
    raise SystemExit('ROOT_PACKET_INVALID')
for name, encoded in files.items():
    with os.fdopen(os.open(packet / name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600), 'wb') as f:
        f.write(base64.b64decode(encoded, validate=True))
"""

RUN_REMOTE = """import os, sys
from pathlib import Path
packet, runtime, candidate, request_id, mode, issuer = sys.argv[1:]
path = Path(packet) / 'owner.token'
with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600), 'wb') as f:
    data = sys.stdin.buffer.read(16385)
    if not data or len(data) > 16384:
        raise SystemExit('OWNER_TOKEN_LENGTH')
    f.write(data)
release = '/home/deploy/disdex-trading/releases/' + runtime
os.chdir(release)
if issuer == 'V4_ONLY':
    os.environ['NODE_PATH'] = release + '/node_modules'
    os.execv('/usr/bin/node', ['/usr/bin/node', '--import', release + '/node_modules/tsx/dist/loader.mjs',
        packet + '/disdex-v4-scoped-hold-preflight.cjs', mode, runtime, candidate, request_id])
if issuer != 'RUNTIME':
    raise SystemExit('V4_ISSUER_MODE_INVALID')
os.execv('/usr/bin/node', ['/usr/bin/node', './node_modules/tsx/dist/cli.mjs',
    'scripts/ops/root/disdex-v4-scoped-hold-preflight.ts', mode, runtime, candidate, request_id])
"""


def private_write(path, text):
    require(bool(text), "PRODUCTION_SSH_CONFIGURATION_REQUIRED")
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as stream:
        stream.write(text.rstrip() + "\n")


def run_isolated_remote(argv, token, renew, timeout=600):
    """Renew only after the authenticated Root observed three real ticks."""
    process = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    receipt, renewed = None, False
    try:
        process.stdin.write(token.encode("ascii") + b"\n")
        process.stdin.flush()
        deadline = time.monotonic() + timeout
        with selectors.DefaultSelector() as selector:
            selector.register(process.stdout, selectors.EVENT_READ)
            while time.monotonic() < deadline:
                if not selector.select(1):
                    continue
                raw = process.stdout.readline(32769)
                if not raw:
                    break
                require(len(raw) <= 32768, "V4_ISOLATED_REMOTE_OUTPUT_INVALID")
                value = json.loads(raw)
                require(isinstance(value, dict), "V4_ISOLATED_REMOTE_OUTPUT_INVALID")
                if value.get("status") == "V4_ISOLATED_READY_FOR_FRESH_SIGNATURE":
                    require(not renewed and set(value) == {"status"} and receipt is None,
                            "V4_ISOLATED_REMOTE_SEQUENCE_INVALID")
                    fresh = check(renew(), r"[A-Za-z0-9+/]{1,16382}={0,2}", "OWNER_TOKEN_INVALID")
                    require(fresh != token, "V4_ISOLATED_RENEWAL_NOT_FRESH")
                    process.stdin.write(fresh.encode("ascii") + b"\n")
                    process.stdin.flush()
                    process.stdin.close()
                    renewed = True
                else:
                    require(renewed and receipt is None and value.get("status") ==
                            "V4_ISOLATED_TIME37_CERTIFICATES_PREPARED", "V4_ISOLATED_REMOTE_OUTPUT_INVALID")
                    receipt = value
        if process.poll() is None and time.monotonic() >= deadline:
            raise ValueError("V4_ISOLATED_REMOTE_TIMEOUT")
        require(process.wait(timeout=120) == 0 and receipt is not None, "V4_ISOLATED_REMOTE_FAILED")
        return receipt
    finally:
        if process.poll() is None:
            if not process.stdin.closed:
                process.stdin.close()
            try:
                process.wait(timeout=120)
            except subprocess.TimeoutExpired:
                process.terminate()
                process.wait(timeout=30)
        if not process.stdin.closed:
            process.stdin.close()
        process.stdout.close()


def main(env):
    require((env.get("GITHUB_REPOSITORY"), env.get("GITHUB_REF"), env.get("GITHUB_ACTOR"), env.get("GITHUB_EVENT_NAME")) ==
            (REPO, "refs/heads/master", "dunamishajime-bit", "workflow_dispatch"), "PROTECTED_WORKFLOW_REQUIRED")
    control = check(env.get("V4_CERT_CANDIDATE_SHA"), r"[a-f0-9]{40}", "CONTROL_SHA_INVALID")
    goal_id = check(env.get("V4_CERT_GOAL_ID"), r"[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}", "GOAL_ID_INVALID")
    ci_run = check(env.get("V4_CERT_CI_RUN_ID"), r"[0-9]{1,20}", "CONTROL_CI_ID_INVALID")
    runtime_ci = check(env.get("V4_CERT_RUNTIME_CI_RUN_ID"), r"[0-9]{1,20}", "RUNTIME_CI_ID_INVALID")
    run = check(env.get("GITHUB_RUN_ID"), r"[0-9]{1,20}", "RUN_ID_INVALID")
    attempt = check(env.get("GITHUB_RUN_ATTEMPT"), r"[0-9]{1,8}", "RUN_ATTEMPT_INVALID")
    modes = ("preflight", "retire-superseded-refresh", "publish", "arm-refresh", "bind-dd", "prepare-monitor", "isolated-prepare",
             *V4_SCOPED_MODES)
    mode = check(env.get("V4_CERT_MODE"), "|".join(modes),
                 "CERTIFICATE_MODE_INVALID")
    port = check(env.get("V4_CERT_VPS_PORT") or "22", r"[0-9]{1,5}", "VPS_PORT_INVALID")
    require(int(port) in range(1, 65536) and env.get("V4_CERT_VPS_HOST") == HOST, "VPS_IDENTITY_MISMATCH")
    runtime, goal_hash, execution_hash, files = load_campaign(Path.cwd() / "owner-plan-candidate", control, goal_id, mode)
    verify_runtime_ci(env["V4_CERT_GITHUB_TOKEN"], runtime_ci, runtime)
    individual = mode in V4_SCOPED_MODES
    isolated = mode == "isolated-prepare"
    metadata_only = mode == "scoped-normalize"
    if isolated or (individual and not metadata_only):
        issuer_ci, issuer_sha = issuer_identity(mode, control, runtime)
        verify_runtime_ci(env["V4_CERT_GITHUB_TOKEN"], issuer_ci, issuer_sha)
        issuer = Path.cwd() / "trusted-v4-issuer"
        issuer_head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=issuer, text=True).strip()
        require(issuer_head == issuer_sha, "V4_ISSUER_SHA_MISMATCH")
    packet_id = hash_bytes(f"{REPO}:{run}:{attempt}".encode())[:32]
    packet = f"{ROOT_TX}/{packet_id}"

    def bridge(action, **body):
        try:
            result = api_json(f"https://{HOST}/api/system/deploy-approval", env["V4_CERT_OWNER_BRIDGE"],
                              {"action": action, "goal_id": goal_id, **body})
        except HTTPError as error:
            from disdex_aster_capacity_root_action import bridge_failure_reason

            raise ValueError(bridge_failure_reason(error).removeprefix("CAPACITY_")) from None
        require(result.get("ok") is True, "OWNER_GOAL_BRIDGE_FAILED")
        return result

    goal_record = bridge("get_goal_status")["approval"]
    goal = goal_record.get("goal", {})
    require(((not individual and mode != "prepare-monitor" and goal.get("operation") == OPERATION
              and goal.get("scope") == SCOPE and goal.get("ordersEnabled") is True)
             or is_monitor_binding_goal(mode, goal) or is_v4_individual_goal(mode, goal, True))
            and goal_record.get("status") in ("APPROVED", "DISPATCHED", "REDEEMED"), "OWNER_PURPOSE_NOT_APPROVED")
    require(not goal_record.get("goalActiveClaim"), "OWNER_PURPOSE_HAS_ACTIVE_CLAIM")

    with tempfile.TemporaryDirectory(prefix="disdex-v4-cert-") as work:
        private_write(Path(work) / "key", env["V4_CERT_VPS_KEY"])
        private_write(Path(work) / "known_hosts", env["V4_CERT_VPS_KNOWN_HOSTS"])
        ssh = ["ssh", "-T", "-i", work + "/key", "-o", "IdentitiesOnly=yes", "-o", "BatchMode=yes",
               "-o", "StrictHostKeyChecking=yes", "-o", "UserKnownHostsFile=" + work + "/known_hosts",
               "-o", "ConnectTimeout=12", "-p", port, "root@" + HOST]

        def remote(argv, data=None, capture=False, timeout=150):
            return subprocess.run(ssh + [shlex.join(argv)], input=data, check=True, timeout=timeout,
                                  stdout=subprocess.PIPE if capture else None)

        executable_files = METADATA_FILES if metadata_only else (
            ISOLATED_FILES if isolated else MONITOR_FILES if mode == "prepare-monitor" else
            BIND_FILES if mode == "bind-dd" else ())
        files.update((name, Path(__file__).with_name(name).read_bytes()) for name in executable_files)
        if isolated or (individual and not metadata_only):
            package = Path(work) / V4_ISSUER_PACKAGE
            subprocess.run(["node", "node_modules/esbuild/bin/esbuild",
                            str(issuer / "scripts/ops/root/disdex-v4-scoped-hold-preflight.ts"),
                            "--bundle", "--platform=node", "--format=cjs", "--packages=external",
                            "--outfile=" + str(package)], check=True, timeout=30)
            if isolated:
                probe = subprocess.run(["node", str(package)], timeout=15, capture_output=True,
                                       env={**os.environ, "NODE_PATH": str(Path.cwd() / "node_modules")})
                require(probe.returncode == 1 and not probe.stdout
                        and probe.stderr.strip() == b"V4_SCOPED_ROOT_PREFLIGHT_ROOT_AND_EXACT_ARGS_REQUIRED",
                        "V4_ISOLATED_ISSUER_ENTRY_NOT_VALIDATED")
            files[V4_ISSUER_PACKAGE] = read_regular(package)
            executable_files += (V4_ISSUER_PACKAGE,)
        remote(["python3", "-c", STAGE_REMOTE, packet], json.dumps({name: base64.b64encode(data).decode()
               for name, data in files.items()}).encode())
        print("V4_SCOPED_CERTIFICATE_PLAN_STAGED", flush=True)
        finished = False
        claimed = False
        try:
            try:
                result = bridge("claim_goal_release", ci_run_id=ci_run, target_sha=control, plan_sha256=goal_hash,
                                execution_plan_sha256=execution_hash, run_id=run, orders_enabled=False)
                claimed = True
            except Exception:
                observed = bridge("get_goal_status")["approval"].get("goalActiveClaim") or {}
                claimed = observed.get("runId") == run
                raise
            require(result.get("candidateSha") == control and result.get("signedPlanSha256") == execution_hash
                    and result.get("ordersEnabled") is False and result.get("runId") == run, "NO_ORDER_OWNER_CLAIM_MISMATCH")
            token = check(result.get("token"), r"[A-Za-z0-9+/]{1,16382}={0,2}", "OWNER_TOKEN_INVALID")
            if isolated:
                def renew():
                    fresh = bridge("claim_goal_release", ci_run_id=ci_run, target_sha=control,
                                   plan_sha256=goal_hash, execution_plan_sha256=execution_hash,
                                   run_id=run, orders_enabled=False)
                    require(fresh.get("candidateSha") == control and fresh.get("signedPlanSha256") == execution_hash
                            and fresh.get("ordersEnabled") is False and fresh.get("runId") == run,
                            "NO_ORDER_OWNER_CLAIM_MISMATCH")
                    return fresh.get("token")
                command = ["python3", "-B", packet + "/disdex_v4_isolated_certification_session.py",
                           packet_id, runtime, control]
                receipt = run_isolated_remote(ssh + [shlex.join(command)], token, renew)
                require(receipt.get("status") == "V4_ISOLATED_TIME37_CERTIFICATES_PREPARED"
                        and receipt.get("sourceSha") == runtime and receipt.get("approvalSourceSha") == control
                        and receipt.get("issuancePlanSha256") == execution_hash and receipt.get("timeRoutes") == 37
                        and receipt.get("ordersEnabled") is False and receipt.get("liveCertificatePublished") is False
                        and all(receipt.get(k) == 0 for k in ("ordersSent", "cancelsSent", "positionChangesSent")),
                        "V4_ISOLATED_ROOT_RECEIPT_INVALID")
                print(json.dumps(receipt, sort_keys=True), flush=True)
                finished = True
                return
            if metadata_only:
                response = remote(["python3", "-B", packet + "/disdex_v4_release_metadata.py", packet_id, control],
                                  token.encode("ascii"), capture=True)
                receipt = json.loads(response.stdout)
                require(receipt.get("status") == "V4_RELEASE_ROOT_METADATA_READY" and receipt.get("sourceSha") == runtime
                        and receipt.get("ordersEnabled") is False
                        and all(type(receipt.get(k)) is int and receipt[k] == 0
                                for k in ("ordersSent", "cancelsSent", "positionChangesSent")),
                        "V4_METADATA_ROOT_RECEIPT_MISMATCH")
                print(json.dumps(receipt, sort_keys=True), flush=True)
                finished = True
                return
            if mode == "prepare-monitor":
                response = remote(["python3", "-B", packet + "/disdex_v4_companion_monitor.py",
                                   packet_id, runtime, control], token.encode("ascii"), capture=True, timeout=720)
                receipt = json.loads(response.stdout)
                require(receipt.get("status") == "V4_COMPANION_MONITOR_ACTIVE" and receipt.get("sourceSha") == runtime
                        and receipt.get("ordersEnabled") is False and receipt.get("monitorCycles") == 3
                        and all(type(receipt.get(k)) is int and receipt[k] == 0
                                for k in ("ordersSent", "cancelsSent", "positionChangesSent")),
                        "V4_COMPANION_MONITOR_RECEIPT_INVALID")
                print(f"V4_COMPANION_MONITOR_ACTIVE runtime={runtime} cycles=3 ordersEnabled=false", flush=True)
                finished = True
                return
            if mode == "bind-dd":
                response = remote(["python3", "-B", packet + "/" + BIND_FILES[0],
                                   packet_id, runtime, control, goal_id, goal["scope"]], token.encode("ascii"), capture=True)
                bound = json.loads(response.stdout)
                require(bound.get("status") in ("DD_SOURCE_BINDING_CREATED", "EXISTING_DD_BINDING_PRESERVED")
                        and bound.get("orderAuthority") is False and bound.get("resetsAccounting") is False
                        and bound.get("runtimeSha", runtime) == runtime and bound.get("runner", "V4") == "V4",
                        "V4_DD_BINDING_RECEIPT_INVALID")
                print(f"V4_DD_SOURCE_READY runtime={runtime} ordersEnabled=false", flush=True)
                finished = True
                return
            execution_mode = V4_SCOPED_MODES.get(mode, mode)
            root_mode = "--publish-certificates" if execution_mode == "publish" else "--preflight-readonly"
            reply = remote(["python3", "-c", RUN_REMOTE, packet, runtime, control, packet_id, root_mode,
                            "V4_ONLY" if individual else "RUNTIME"],
                           token.encode("ascii"), capture=True)
            result = json.loads(reply.stdout)
            expected = "V4_SCOPED_HOLD_CERTIFICATES_PUBLISHED" if execution_mode == "publish" else "V4_SCOPED_HOLD_ISSUANCE_PREFLIGHT_PASS"
            require(result.get("status") == expected and result.get("sourceSha") == runtime
                    and result.get("approvalSourceSha") == control and result.get("ordersEnabled") is False
                    and all(type(result.get(k)) is int and result[k] == 0 for k in ("ordersSent", "cancelsSent", "positionChangesSent")),
                    "ROOT_CERTIFICATE_RECEIPT_MISMATCH")
            print(f"{expected} runtime={runtime} control={control} ordersEnabled=false", flush=True)
            if execution_mode in ("arm-refresh", "retire-superseded-refresh"):
                scheduler = Path(__file__).with_name("disdex_v4_scoped_refresh_schedule.py").read_text(encoding="utf-8")
                args = ["python3", "-c", scheduler, packet, runtime]
                if execution_mode == "retire-superseded-refresh":
                    args.append(execution_mode)
                scheduled = remote(args, capture=True)
                receipt = json.loads(scheduled.stdout)
                expected_status = ("V4_SUPERSEDED_REFRESH_RETIRED" if execution_mode == "retire-superseded-refresh"
                                   else "V4_SCOPED_REFRESH_SCHEDULE_ACTIVE")
                require(receipt.get("status") == expected_status and receipt.get("sourceSha") == runtime
                        and receipt.get("ordersEnabled") is False
                        and all(type(receipt.get(k)) is int and receipt[k] == 0 for k in ("ordersSent", "cancelsSent", "positionChangesSent")),
                        "V4_REFRESH_SCHEDULER_RECEIPT_MISMATCH")
                print(f"{expected_status} runtime={runtime} ordersEnabled=false", flush=True)
            finished = True
        finally:
            try:
                remote(["/usr/bin/rm", "-f", "--", packet + "/owner.token",
                        *[packet + "/" + name for name in executable_files]])
            finally:
                if claimed:
                    final = bridge("finish_goal_release", run_id=run, outcome="success" if finished else "failure", final=False)
                    require(final.get("status") == "APPROVED", "OWNER_PURPOSE_NOT_RELEASED")


if __name__ == "__main__":
    try:
        main(os.environ)
    except Exception as error:
        message = str(error)
        print(message if re.fullmatch(r"[A-Z][A-Z_0-9]{3,100}", message) else "V4_SCOPED_CERTIFICATION_ACTION_BLOCKED", file=sys.stderr)
        sys.exit(1)

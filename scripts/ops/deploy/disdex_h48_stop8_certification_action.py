"""Protected transport for H48 STOP8 certificates and scoped order authority."""
from __future__ import annotations

import base64
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tempfile
from urllib.error import HTTPError, URLError

from disdex_aster_capacity_root_action import bridge_failure_reason
from disdex_v4_scoped_certification_action import (
    HOST, REPO, api_json, check, private_write, read_regular, require, verify_runtime_ci,
)
from disdex_h48_stop8_preactivation import (
    V4_DD_REJECTION_REPAIR, V4_DD_REJECTION_REPAIR_CI, V4_FILES,
    V4_Q102_HELD_FRESHNESS, V4_Q102_HELD_FRESHNESS_CI,
    V4_Q102_QUOTE_WAIT, V4_Q102_QUOTE_WAIT_CI, V4_H48_CERTIFICATE_RETRY, V4_H48_CERTIFICATE_RETRY_CI,
    V4_BUDGET_PRIORITY_RECOVERY, V4_BUDGET_PRIORITY_RECOVERY_CI,
    V4_PEER_REVIEW_RECOVERY, V4_PEER_REVIEW_RECOVERY_CI,
    V4_API_WAIT_REDUCTION, V4_API_WAIT_REDUCTION_CI, V4_IDLE_STALE_RECOVERY, V4_IDLE_STALE_RECOVERY_CI,
    V4_ENTRY_HOLD_RECOVERY, V4_ENTRY_HOLD_RECOVERY_CI,
    V4_ENTRY_ROUNDTRIP_RECOVERY, V4_ENTRY_ROUNDTRIP_RECOVERY_CI,
)

SCOPE = "HYPE_TREND_LONG"
OPERATION = "HYPE_STABLE4_H48_STOP8_LIVE"
POLICY = "H48_R4_RESIDENT_STOP8"
V4_COMPANION_SHA = "c23a63e8e89c9869869c42de1df0a90d9261b23b"
PERMIT_RUNTIME_SHA = "a8808a1f5b9295ca4bbb00d3fb16c4faefe89084"
CAPACITY_RUNTIME_SHA = "6d10d5f20fa0c0f1c018d2157cea6543be016506"
GUARD_RUNTIME_SHA = "c5b94b99d83ceac8f64b37bddb6318f8008b50fe"
GUARD_SUCCESSOR_RUNTIME_SHA = "83a59606dbd20a216017b8eb10e2c7ecae40bfa0"
HYPE_MARKET_READ_RUNTIME_SHA = "6bce028ec5c3b2becb1f969cca8efacc316377bd"
GUARD_RUNTIMES = (GUARD_RUNTIME_SHA, GUARD_SUCCESSOR_RUNTIME_SHA, HYPE_MARKET_READ_RUNTIME_SHA)
COMPANION_BY_HYPE_RUNTIME = {
    PERMIT_RUNTIME_SHA: V4_COMPANION_SHA,
    GUARD_RUNTIME_SHA: "feb2a1de035ec3f504049398876c28ccef6136f4",
    GUARD_SUCCESSOR_RUNTIME_SHA: V4_ENTRY_HOLD_RECOVERY,
    HYPE_MARKET_READ_RUNTIME_SHA: V4_ENTRY_ROUNDTRIP_RECOVERY,
    CAPACITY_RUNTIME_SHA: "63e4c01df16e127647a73c8f11e20a4729bfd39c",
}
PERMIT_COMMIT = "disdex_h48_stop8_permit_commit.py"
PERMIT_FILES = (PERMIT_COMMIT, "disdex_owner_approval.py", "disdex_deployment_contract.py")
PERMIT_RENEWAL = "disdex_h48_stop8_permit_renewal.py"
PERMIT_PREFLIGHT = "disdex_h48_stop8_permit_preflight.py"
CERTIFICATE_RENEWAL = "disdex_h48_stop8_certificate_renewal.py"
PROJECTION_REPAIR_APPLY_RUN = "49062842902"
PROJECTION_REPAIR_CONTROLLER = "7b28d56182607c9241ac55899233e3af9b8507f8"
RENEWAL_FILES = (PERMIT_RENEWAL, PERMIT_PREFLIGHT, CERTIFICATE_RENEWAL, "disdex_aster_capacity_account_lease.py",
                 "disdex_aster_capacity_config_packet.py", "disdex_aster_capacity_recovery_files.py",
                 "disdex_stable4_pinned_boot_restore.py")
STAGING = "/var/lib/disdex/unified-deploy/h48-stop8-certificate-staging"
SHA = r"[a-f0-9]{40}"
DIGEST = r"[a-f0-9]{64}"
UUID = r"[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}"
RUN = r"[0-9]{1,20}"

STAGE_ROOT = """import os,stat,sys
from pathlib import Path
stage = Path(sys.argv[1])
stage.parent.mkdir(mode=0o755, exist_ok=True)
meta = stage.parent.lstat()
if not stat.S_ISDIR(meta.st_mode) or meta.st_uid or meta.st_gid or meta.st_mode & 0o022:
    raise SystemExit('H48_STOP8_UNTRUSTED_STAGING_PARENT')
stage.mkdir(mode=0o700)
data = sys.stdin.buffer.read(16385)
if not 0 < len(data) <= 16384:
    raise SystemExit('H48_STOP8_PLAN_LENGTH')
with os.fdopen(os.open(stage/'plan.json',os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o444),'wb') as f:
    f.write(data)
"""

RUN_ROOT = """import os,sys
mode,runtime,plan,goal,run = sys.argv[1:]
release='/home/deploy/disdex-trading/releases/'+runtime
os.chdir(release)
os.execv('/usr/bin/node',['/usr/bin/node','./node_modules/tsx/dist/cli.mjs',
    'scripts/disdex-hype-h48-stop8-issue-certificate.ts',mode,runtime,plan,goal,run])
"""

PREACTIVATION_FILES = (
    "disdex_h48_stop8_preactivation.py", "disdex_h48_stop8_native_unit.py",
    "disdex_runner_scoped_order_enable.py",
)
SHADOW_RECOVERY = "disdex_hype_shadow_timeout_recovery.py"
STAGE_CODE = """import os,stat,sys
from pathlib import Path
path = Path(sys.argv[1])
meta = path.parent.lstat()
if not stat.S_ISDIR(meta.st_mode) or meta.st_uid or meta.st_gid or stat.S_IMODE(meta.st_mode) != 0o700:
    raise SystemExit('H48_STOP8_UNTRUSTED_STAGING_DIRECTORY')
data = sys.stdin.buffer.read(262145)
if not 0 < len(data) <= 262144:
    raise SystemExit('H48_STOP8_CONTROL_FILE_LENGTH')
with os.fdopen(os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o444),'wb') as f:
    f.write(data)
    f.flush()
    os.fsync(f.fileno())
"""


def digest(data):
    return hashlib.sha256(data).hexdigest()


def safe_error(error):
    if isinstance(error, HTTPError):
        return f"H48_STOP8_HTTP_{error.code}"
    if isinstance(error, (TimeoutError, subprocess.TimeoutExpired)):
        return "H48_STOP8_TRANSPORT_TIMEOUT"
    if isinstance(error, URLError):
        return "H48_STOP8_NETWORK_FAILURE"
    if isinstance(error, subprocess.CalledProcessError):
        return f"H48_STOP8_SUBPROCESS_EXIT_{error.returncode}"
    if isinstance(error, OSError) and isinstance(error.errno, int):
        return f"H48_STOP8_TRANSPORT_ERRNO_{error.errno}"
    message = str(error)
    return message if re.fullmatch(r"[A-Z][A-Z_0-9]{3,100}", message) else "H48_STOP8_CERTIFICATION_ACTION_BLOCKED"


def owner_bridge_request(secret, action, goal_id, **body):
    try:
        result = api_json(f"https://{HOST}/api/system/deploy-approval", secret,
                          {"action": action, "goal_id": goal_id, **body})
    except HTTPError as error:
        reason = bridge_failure_reason(error).removeprefix("CAPACITY_BRIDGE_")
        raise ValueError("H48_STOP8_OWNER_BRIDGE_" + reason) from None
    require(result.get("ok") is True, "H48_STOP8_OWNER_BRIDGE_FAILED")
    return result


def verified_source_digest(token, runtime, path):
    value = api_json(f"https://api.github.com/repos/{REPO}/contents/{path}?ref={runtime}", token)
    require(value.get("type") == "file" and value.get("encoding") == "base64"
            and value.get("path") == path and type(value.get("size")) is int,
            "H48_STOP8_IMMUTABLE_SOURCE_REQUIRED")
    source = base64.b64decode("".join(value["content"].split()), validate=True)
    require(0 < len(source) == value["size"] <= 262_144, "H48_STOP8_IMMUTABLE_SOURCE_INVALID")
    return digest(source)


def read_companion_v4_proof(token, ci_run, hype_runtime=PERMIT_RUNTIME_SHA, *, renewing=False):
    run = check(ci_run, RUN, "H48_COMPATIBLE_V4_CI_REQUIRED")
    source = COMPANION_BY_HYPE_RUNTIME.get(hype_runtime)
    require(source is not None, "H48_UNREVIEWED_COMPANION_PAIR")
    if hype_runtime == HYPE_MARKET_READ_RUNTIME_SHA:
        require(run == V4_ENTRY_ROUNDTRIP_RECOVERY_CI, "H48_UNREVIEWED_COMPANION_PAIR")
    if hype_runtime == GUARD_SUCCESSOR_RUNTIME_SHA:
        if renewing and run == V4_ENTRY_ROUNDTRIP_RECOVERY_CI:
            source = V4_ENTRY_ROUNDTRIP_RECOVERY
        else:
            require(run == V4_ENTRY_HOLD_RECOVERY_CI, "H48_UNREVIEWED_COMPANION_PAIR")
    if renewing and hype_runtime == GUARD_RUNTIME_SHA and run == V4_DD_REJECTION_REPAIR_CI:
        source = V4_DD_REJECTION_REPAIR
    if renewing and hype_runtime == GUARD_RUNTIME_SHA and run == V4_Q102_HELD_FRESHNESS_CI:
        source = V4_Q102_HELD_FRESHNESS
    if renewing and hype_runtime == GUARD_RUNTIME_SHA and run == V4_Q102_QUOTE_WAIT_CI:
        source = V4_Q102_QUOTE_WAIT
    if renewing and hype_runtime == GUARD_RUNTIME_SHA and run == V4_H48_CERTIFICATE_RETRY_CI:
        source = V4_H48_CERTIFICATE_RETRY
    if renewing and hype_runtime == GUARD_RUNTIME_SHA and run == V4_BUDGET_PRIORITY_RECOVERY_CI:
        source = V4_BUDGET_PRIORITY_RECOVERY
    if renewing and hype_runtime == GUARD_RUNTIME_SHA and run == V4_PEER_REVIEW_RECOVERY_CI:
        source = V4_PEER_REVIEW_RECOVERY
    if renewing and hype_runtime == GUARD_RUNTIME_SHA and run == V4_API_WAIT_REDUCTION_CI:
        source = V4_API_WAIT_REDUCTION
    if renewing and hype_runtime == GUARD_RUNTIME_SHA and run == V4_IDLE_STALE_RECOVERY_CI:
        source = V4_IDLE_STALE_RECOVERY
    if renewing and hype_runtime == GUARD_RUNTIME_SHA and run == V4_ENTRY_HOLD_RECOVERY_CI:
        source = V4_ENTRY_HOLD_RECOVERY
    verify_runtime_ci(token, run, source)
    return {"sourceSha": source,
            "files": {path: verified_source_digest(token, source, path) for path in V4_FILES}}


def load_campaign(root, control, goal_id):
    actual = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True).strip()
    require(actual == control, "H48_STOP8_CONTROL_SHA_MISMATCH")
    folder = root / "docs" / "implementation"
    envelope = read_regular(folder / "goal-campaigns" / (goal_id + ".json"))
    plan = read_regular(folder / "h48-stop8-certification" / goal_id / "plan.json")
    body, campaign = json.loads(plan), json.loads(envelope)
    runtime = check(body.get("sourceSha"), SHA, "H48_STOP8_RUNTIME_SHA_INVALID")
    require(runtime != control and body.get("schema") == "disdex-h48-stop8-certificate-plan/v2"
            and body.get("operation") == OPERATION and body.get("scope") == SCOPE
            and body.get("policy") == POLICY and body.get("certificateOnly") is True
            and body.get("separateOrderPermitRequired") is True and body.get("residentStopRequired") is True
            and body.get("residentTakeProfitRequired") is False and body.get("holdHours") == 48
            and body.get("stopTriggerPct") == 8 and body.get("targetHypeGross") == 1.5
            and body.get("sizingAsset") == "USDT" and body.get("sizingAccount") == "ASTER_FUTURES",
            "H48_STOP8_PROTECTED_RUNTIME_PLAN_REQUIRED")
    require(campaign.get("kind") == "SWITCH_STRATEGY_LOGIC" and campaign.get("operation") == OPERATION
            and campaign.get("scope") == campaign.get("subject") == SCOPE
            and campaign.get("strategyId") == POLICY and campaign.get("ordersEnabled") is True
            and campaign.get("target") == HOST and campaign.get("runtimeSourceSha") == runtime
            and campaign.get("executionPlanSha256") == digest(plan),
            "H48_STOP8_OWNER_CAMPAIGN_MISMATCH")
    return runtime, digest(envelope), digest(plan), plan


def main(env):
    require((env.get("GITHUB_REPOSITORY"), env.get("GITHUB_REF"), env.get("GITHUB_ACTOR"), env.get("GITHUB_EVENT_NAME"))
            == (REPO, "refs/heads/master", "dunamishajime-bit", "workflow_dispatch"), "PROTECTED_WORKFLOW_REQUIRED")
    control = check(env.get("H48_CONTROL_SHA"), SHA, "H48_STOP8_CONTROL_INVALID")
    goal_id = check(env.get("H48_GOAL_ID"), UUID, "H48_STOP8_GOAL_ID_INVALID")
    ci_run = check(env.get("H48_CONTROL_CI"), RUN, "H48_STOP8_CONTROL_CI_INVALID")
    runtime_ci = check(env.get("H48_RUNTIME_CI"), RUN, "H48_STOP8_RUNTIME_CI_INVALID")
    run = check(env.get("GITHUB_RUN_ID"), RUN, "H48_STOP8_RUN_INVALID")
    mode = check(env.get("H48_MODE"), r"preflight|publish|permit-preflight|permit-activate|permit-prepare-private|permit-renew-capacity|permit-reauthorize-expired|permit-recover-capacity-lease|certificate-prepare-renewal|certificate-apply-renewal|certificate-repair-projection|prepare-unit|bind-dd|preactivate|recover-shadow-timeout",
                 "H48_STOP8_MODE_INVALID")
    private_permit = mode == "permit-prepare-private"
    recertify = mode == "permit-reauthorize-expired"
    renewing = mode == "permit-renew-capacity" or recertify
    rotating = mode.startswith("certificate-")
    apply_certificate = mode == "certificate-apply-renewal"
    repair_projection = mode == "certificate-repair-projection"
    maintenance = env.get("H48_MAINTENANCE_ENABLED") == "true"
    preparation_run = env.get("H48_CERTIFICATE_PREPARE_RUN") or ""
    require((not rotating or maintenance) and (not maintenance or rotating or mode == "permit-renew-capacity")
            and (re.fullmatch(RUN, preparation_run) is not None and preparation_run != run if apply_certificate
                 else not preparation_run), "H48_STOP8_MAINTENANCE_ARGUMENTS_INVALID")
    recovering_lease = mode == "permit-recover-capacity-lease"
    build_permit = private_permit or renewing or rotating or recovering_lease or mode == "permit-activate"
    port = check(env.get("H48_VPS_PORT") or "22", r"[0-9]{1,5}", "H48_STOP8_PORT_INVALID")
    require(int(port) in range(1, 65536) and env.get("H48_VPS_HOST") == HOST, "H48_STOP8_VPS_IDENTITY_MISMATCH")
    runtime, goal_hash, plan_hash, plan = load_campaign(Path.cwd() / "owner-plan-candidate", control, goal_id)
    verify_runtime_ci(env["H48_GITHUB_TOKEN"], runtime_ci, runtime)
    require(not (private_permit or renewing) or runtime in (CAPACITY_RUNTIME_SHA, *GUARD_RUNTIMES),
            "H48_CAPACITY_PAIR_INVALID")
    require(not recertify or runtime in GUARD_RUNTIMES, "H48_RECERTIFY_SCOPE_INVALID")
    require(not maintenance or runtime in GUARD_RUNTIMES, "H48_STOP8_MAINTENANCE_SCOPE_INVALID")
    require(not recovering_lease or runtime == CAPACITY_RUNTIME_SHA, "H48_CAPACITY_PAIR_INVALID")
    require(not repair_projection or runtime == GUARD_RUNTIME_SHA, "H48_ROTATION_ORIGIN_RUN_UNVERIFIED")
    require(runtime not in GUARD_RUNTIMES or private_permit or renewing or rotating or not (build_permit or mode == "preactivate"),
            "H48_GUARD_PERMIT_ROUTE_INVALID")
    if apply_certificate or repair_projection:
        origin_run = PROJECTION_REPAIR_APPLY_RUN if repair_projection else preparation_run
        origin_sha = PROJECTION_REPAIR_CONTROLLER if repair_projection else env.get("GITHUB_SHA")
        origin = api_json(f"https://api.github.com/repos/{REPO}/actions/runs/{origin_run}", env["H48_GITHUB_TOKEN"])
        require(origin.get("head_sha") == origin_sha and origin.get("head_branch") == "master"
                and origin.get("status") == "completed" and origin.get("conclusion") == "success"
                and origin.get("event") == "workflow_dispatch" and (origin.get("actor") or {}).get("login") == "dunamishajime-bit"
                and origin.get("path") == ".github/workflows/disdex-stable4-h48-stop8-certification.yml",
                "H48_ROTATION_ORIGIN_RUN_UNVERIFIED")
    if recovering_lease:
        origin = api_json(f"https://api.github.com/repos/{REPO}/actions/runs/48150674983", env["H48_GITHUB_TOKEN"])
        require(origin.get("head_sha") == "50d285118c8e81027882b74b2c86c863ba06f185"
                and origin.get("status") == "completed" and origin.get("conclusion") == "success"
                and origin.get("path") == ".github/workflows/disdex-stable4-h48-stop8-certification.yml",
                "H48_RENEWAL_ORPHAN_ORIGIN_NOT_COMPLETE")
    if build_permit:
        checked = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd="h48-verified-source", text=True).strip()
        require(runtime in COMPANION_BY_HYPE_RUNTIME and runtime == checked, "H48_PERMIT_BUILD_RUNTIME_MISMATCH")
        preparation = read_regular(Path.cwd() / ".h48-permit-preparation.mjs")
    runtime_digests = [
        verified_source_digest(env["H48_GITHUB_TOKEN"], runtime, path)
        for path in ("scripts/disdex-hype-h48-stop8-issue-certificate.ts",
                     "scripts/disdex-hype-h48-native-live.ts")
    ] if mode == "publish" else []
    v4_proof = (read_companion_v4_proof(env["H48_GITHUB_TOKEN"], env.get("H48_V4_COMPANION_CI"), runtime,
                                        renewing=renewing or rotating)
                if mode == "preactivate" or build_permit else {})
    print("H48_STOP8_EXACT_CANDIDATE_VERIFIED", flush=True)
    installer = Path(__file__).with_name("disdex_h48_stop8_native_unit.py").read_text(encoding="utf-8")

    def bridge(action, **body):
        return owner_bridge_request(env["H48_OWNER_BRIDGE"], action, goal_id, **body)

    record = bridge("get_goal_status")["approval"]
    charter = record.get("goal") or {}
    require(record.get("status") in ("APPROVED", "DISPATCHED", "REDEEMED") and not record.get("goalActiveClaim")
            and charter.get("kind") == "SWITCH_STRATEGY_LOGIC" and charter.get("operation") == OPERATION
            and charter.get("scope") == charter.get("subject") == SCOPE and charter.get("strategyId") == POLICY
            and charter.get("ordersEnabled") is True and charter.get("target") == HOST,
            "H48_STOP8_EXACT_OWNER_GOAL_REQUIRED")
    print("H48_STOP8_OWNER_GOAL_READY", flush=True)

    with tempfile.TemporaryDirectory(prefix="disdex-h48-stop8-") as work:
        private_write(Path(work) / "key", env["H48_VPS_KEY"])
        private_write(Path(work) / "hosts", env["H48_VPS_KNOWN_HOSTS"])
        ssh = ["ssh", "-T", "-i", work + "/key", "-o", "IdentitiesOnly=yes", "-o", "BatchMode=yes",
               "-o", "StrictHostKeyChecking=yes", "-o", "UserKnownHostsFile=" + work + "/hosts",
               "-o", "ConnectTimeout=12", "-p", port, "root@" + HOST]

        def remote(args, data=None, capture=False, timeout=120):
            return subprocess.run(ssh + [shlex.join(args)], input=data, check=True, timeout=timeout,
                                  stdout=subprocess.PIPE if capture else None)

        stage = STAGING + "/" + run
        remote(["python3", "-c", STAGE_ROOT, stage], plan)
        staged = [stage + "/plan.json"]
        claimed = finished = False
        try:
            if mode in ("preactivate", "recover-shadow-timeout") or build_permit:
                code = (*PREACTIVATION_FILES, SHADOW_RECOVERY) if mode == "recover-shadow-timeout" else PREACTIVATION_FILES
                if build_permit:
                    code += PERMIT_FILES
                    staged.append(stage + "/permit-preparation.mjs")
                    remote(["python3", "-c", STAGE_CODE, staged[-1]], preparation)
                if renewing or rotating or recovering_lease:
                    code += RENEWAL_FILES
                for name in code:
                    staged.append(stage + "/" + name)
                    remote(["python3", "-c", STAGE_CODE, staged[-1]], Path(__file__).with_name(name).read_bytes())
            print("H48_STOP8_ROOT_PACKET_STAGED", flush=True)
            if renewing or (rotating and not repair_projection):
                preflight_mode = ["--reauthorize-expired"] if recertify else []
                preflight = json.loads(remote([
                    "python3", "-B", stage + "/" + PERMIT_PREFLIGHT,
                    *preflight_mode, runtime, run, json.dumps(v4_proof),
                ], capture=True, timeout=90).stdout)
                require(preflight.get("status") == "H48_RENEWAL_LOCAL_PREFLIGHT_PASS"
                        and preflight.get("sourceSha") == runtime
                        and preflight.get("companionV4Sha") == v4_proof["sourceSha"]
                        and all(type(preflight.get(key)) is int and preflight[key] == 0
                                for key in ("ordersSent", "cancelsSent", "positionChangesSent")),
                        "H48_RENEWAL_LOCAL_PREFLIGHT_RECEIPT_INVALID")
                print("H48_RENEWAL_LOCAL_PREFLIGHT_PASS", flush=True)
            try:
                reply = bridge("claim_goal_release", ci_run_id=ci_run, target_sha=control, plan_sha256=goal_hash,
                               execution_plan_sha256=plan_hash, run_id=run, orders_enabled=True)
                claimed = True
            except Exception:
                active = bridge("get_goal_status")["approval"].get("goalActiveClaim") or {}
                claimed = active.get("runId") == run
                raise
            require(reply.get("candidateSha") == control and reply.get("signedPlanSha256") == plan_hash
                    and reply.get("ordersEnabled") is True and reply.get("runId") == run, "H48_STOP8_CLAIM_IDENTITY_MISMATCH")
            print("H48_STOP8_EXACT_OWNER_CLAIM_ACTIVE", flush=True)
            token = check(reply.get("token"), r"[A-Za-z0-9+/]{1,16382}={0,2}", "H48_STOP8_TOKEN_INVALID")
            if mode == "publish":
                metadata = json.loads(remote(["python3", "-c", installer, "normalize-release-group",
                                              runtime, *runtime_digests], capture=True).stdout)
                require(metadata.get("status") == "H48_STOP8_IMMUTABLE_ARTIFACTS_VERIFIED"
                        and metadata.get("sourceSha") == runtime and metadata.get("ordersEnabled") is False
                        and all(type(metadata.get(k)) is int and metadata[k] == 0
                                for k in ("ordersSent", "cancelsSent", "positionChangesSent")),
                        "H48_STOP8_IMMUTABLE_RECEIPT_INVALID")
            root_mode = "permit-preflight" if mode in ("prepare-unit", "bind-dd", "preactivate", "recover-shadow-timeout") or build_permit else mode
            response = remote(["python3", "-c", RUN_ROOT, "--" + root_mode, runtime, plan_hash, goal_id, run],
                              token.encode("ascii"), capture=True)
            receipt = json.loads(response.stdout)
            expected = {
                "preflight": "H48_STOP8_CERTIFICATE_PREFLIGHT_ONLY",
                "publish": "CERTIFICATE_FILES_READBACK_VALID_NO_ORDER_GRANT",
                "permit-preflight": "H48_STOP8_PERMIT_PREPARATION_ONLY",
            }[root_mode]
            require(receipt.get("status") == expected and receipt.get("sourceSha", receipt.get("approvedSha")) == runtime
                    and receipt.get("planSha256") == plan_hash and receipt.get("ordersEnabled") is False
                    and receipt.get("orderPermitIssued") is False, "H48_STOP8_ROOT_RECEIPT_INVALID")
            print(f"{expected} runtime={runtime} ordersEnabled=false", flush=True)
            if mode == "prepare-unit":
                installed = json.loads(remote(["python3", "-c", installer, "prepare-unit",
                                               runtime, plan_hash], capture=True).stdout)
                require(installed.get("status") == "H48_STOP8_INACTIVE_NATIVE_UNIT_PREPARED"
                        and installed.get("sourceSha") == runtime and installed.get("planSha256") == plan_hash
                        and installed.get("ordersEnabled") is False and installed.get("orderPermitIssued") is False
                        and all(type(installed.get(k)) is int and installed[k] == 0
                                for k in ("ordersSent", "cancelsSent", "positionChangesSent")),
                        "H48_STOP8_INACTIVE_UNIT_RECEIPT_INVALID")
                print(f"H48_STOP8_INACTIVE_NATIVE_UNIT_PREPARED runtime={runtime} ordersEnabled=false", flush=True)
            if mode == "bind-dd":
                binder = Path(__file__).with_name("disdex_stable4_live_dd_prepare.py").read_text(encoding="utf-8")
                binder += '\nimport sys\nprint(json.dumps(bind_live_dd_source(sys.argv[1], "HYPE", sys.argv[2])))\n'
                bound = json.loads(remote(["python3", "-c", binder, runtime, goal_id], capture=True).stdout)
                require(bound.get("status") in ("DD_SOURCE_BINDING_CREATED", "EXISTING_DD_BINDING_PRESERVED")
                        and bound.get("orderAuthority") is False and bound.get("resetsAccounting") is False
                        and bound.get("runtimeSha", runtime) == runtime and bound.get("runner", "HYPE") == "HYPE",
                        "H48_STOP8_DD_BINDING_RECEIPT_INVALID")
                print(f"H48_STOP8_DD_SOURCE_READY runtime={runtime} ordersEnabled=false", flush=True)
            if mode in ("preactivate", "recover-shadow-timeout"):
                preactivation = mode == "preactivate"
                script = PREACTIVATION_FILES[0] if preactivation else SHADOW_RECOVERY
                result = json.loads(remote([
                    "python3", "-B", stage + "/" + script,
                    runtime, plan_hash, json.dumps(v4_proof) if preactivation else run,
                ], capture=True, timeout=360).stdout)
                times = result.get("completedCycleTimestamps")
                expected = "H48_STOP8_NATIVE_PREACTIVATION_PASS" if preactivation else "HYPE_SHADOW_READ_TIMEOUT_RECOVERY_PASS"
                require(result.get("status") == expected
                        and result.get("sourceSha") == runtime and result.get("planSha256") == plan_hash
                        and result.get("killSwitchSha256") == json.loads(plan)["killSwitchSha256"]
                        and result.get("ordersEnabled") is False and result.get("orderPermitIssued") is False
                        and isinstance(times, list) and len(times) == 3
                        and all(type(t) is int for t in times) and times[0] < times[1] < times[2]
                        and all(type(result.get(k)) is int and result[k] == 0
                                for k in ("ordersSent", "cancelsSent", "positionChangesSent")),
                        "H48_STOP8_NATIVE_PREACTIVATION_RECEIPT_INVALID")
                print(json.dumps(result, sort_keys=True), flush=True)
            if private_permit:
                result = json.loads(remote([
                    "python3", "-B", stage + "/" + PERMIT_COMMIT, "--private-capacity",
                    runtime, plan_hash, goal_id, run, json.dumps(v4_proof),
                ], data=token.encode("ascii"), capture=True, timeout=160).stdout)
                require(result.get("status") == "H48_CAPACITY_PERMIT_PREPARED_WITHOUT_ACTIVATION"
                        and result.get("sourceSha") == runtime and result.get("companionV4Sha") == v4_proof["sourceSha"]
                        and result.get("planSha256") == plan_hash and result.get("approvalId") == goal_id
                        and result.get("runId") == run and result.get("ordersEnabled") is False
                        and result.get("orderPermitIssued") is False
                        and re.fullmatch(DIGEST, result.get("permitSha256", ""))
                        and all(type(result.get(k)) is int and result[k] == 0
                                for k in ("ordersSent", "cancelsSent", "positionChangesSent")),
                        "H48_CAPACITY_PRIVATE_PERMIT_RECEIPT_INVALID")
                print(json.dumps(result, sort_keys=True), flush=True)
            if mode == "permit-activate":
                result = json.loads(remote([
                    "python3", "-B", stage + "/" + PERMIT_COMMIT, runtime, plan_hash, goal_id, run, json.dumps(v4_proof),
                ], data=token.encode("ascii"), capture=True, timeout=230).stdout)
                times = result.get("completedCycleTimestamps")
                require(result.get("status") == "H48_STOP8_SCOPED_PERMIT_COMMITTED"
                        and result.get("sourceSha") == runtime and result.get("planSha256") == plan_hash
                        and result.get("approvalId") == goal_id
                        and result.get("killSwitchSha256") == json.loads(plan)["killSwitchSha256"]
                        and result.get("ordersEnabled") is True and result.get("orderPermitIssued") is True
                        and re.fullmatch(DIGEST, result.get("permitSha256", ""))
                        and type(result.get("pid")) is int and result["pid"] > 0
                        and isinstance(times, list) and len(times) == 3
                        and all(type(t) is int for t in times) and times[0] < times[1] < times[2]
                        and all(type(result.get(k)) is int and result[k] == 0
                                for k in ("ordersSent", "cancelsSent", "positionChangesSent")),
                        "H48_STOP8_SCOPED_PERMIT_RECEIPT_INVALID")
                print(json.dumps(result, sort_keys=True), flush=True)
            if renewing:
                reissue = ["--maintenance"] if maintenance else ["--reauthorize-expired"] if recertify else []
                result = json.loads(remote([
                    "python3", "-B", stage + "/" + PERMIT_RENEWAL, *reissue,
                    runtime, plan_hash, goal_id, run, json.dumps(v4_proof),
                ], data=token.encode("ascii"), capture=True, timeout=285).stdout)
                expected = "H48_STOP8_EXPIRED_PERMIT_REAUTHORIZED" if recertify else "H48_STOP8_SCOPED_PERMIT_RENEWED"
                require(result.get("status") == expected
                        and result.get("sourceSha") == runtime and result.get("planSha256") == plan_hash
                        and result.get("killSwitchSha256") == json.loads(plan)["killSwitchSha256"]
                        and re.fullmatch(DIGEST, result.get("permitSha256", ""))
                        and re.fullmatch(DIGEST, result.get("bootPlanSha256", ""))
                        and type(result.get("permitExpiresAt")) is int
                        and type(result.get("pid")) is int and result["pid"] > 0
                        and all(type(result.get(k)) is int and result[k] == 0
                                for k in ("ordersSent", "cancelsSent", "positionChangesSent")),
                        "H48_RENEWAL_RECEIPT_INVALID")
                print(json.dumps(result, sort_keys=True), flush=True)
            if rotating:
                root_certificate_mode = "repair-projection" if repair_projection else "apply" if apply_certificate else "prepare"
                result = json.loads(remote([
                    "python3", "-B", stage + "/" + CERTIFICATE_RENEWAL, root_certificate_mode,
                    runtime, plan_hash, goal_id, run, json.dumps(v4_proof), preparation_run,
                ], data=token.encode("ascii"), capture=True, timeout=285).stdout)
                expected = {"apply": "H48_STOP8_CERTIFICATE_RENEWED",
                            "prepare": "H48_STOP8_CERTIFICATE_RENEWAL_PREPARED",
                            "repair-projection": "H48_STOP8_ISSUANCE_PROJECTION_RECONCILED"}[root_certificate_mode]
                require(result.get("status") == expected and result.get("sourceSha") == runtime
                        and result.get("planSha256") == plan_hash and re.fullmatch(DIGEST, result.get("certificateSha256", ""))
                        and type(result.get("certificateExpiresAt")) is int
                        and all(type(result.get(k)) is int and result[k] == 0
                                for k in ("ordersSent", "cancelsSent", "positionChangesSent")),
                        "H48_ROTATION_RECEIPT_INVALID")
                if repair_projection:
                    require(result.get("appliedRunId") == PROJECTION_REPAIR_APPLY_RUN
                            and result.get("killSwitchSha256") == json.loads(plan)["killSwitchSha256"]
                            and re.fullmatch(DIGEST, result.get("receiptSha256", ""))
                            and re.fullmatch(DIGEST, result.get("bootPlanSha256", ""))
                            and type(result.get("projectionChanged")) is bool,
                            "H48_ROTATION_REPAIR_RECEIPT_INVALID")
                elif apply_certificate:
                    require(result.get("preparationRunId") == preparation_run
                            and result.get("killSwitchSha256") == json.loads(plan)["killSwitchSha256"]
                            and re.fullmatch(DIGEST, result.get("bootPlanSha256", "")), "H48_ROTATION_APPLY_RECEIPT_INVALID")
                else:
                    require(result.get("runId") == run and result.get("goalId") == goal_id
                            and result.get("ordersEnabled") is False, "H48_ROTATION_PREPARE_RECEIPT_INVALID")
                print(json.dumps(result, sort_keys=True), flush=True)
            if recovering_lease:
                result = json.loads(remote([
                    "python3", "-B", stage + "/" + PERMIT_RENEWAL, "--recover-committed-lease",
                    runtime, plan_hash, goal_id, run, json.dumps(v4_proof),
                ], data=token.encode("ascii"), capture=True, timeout=250).stdout)
                require(result.get("status") == "H48_RENEWAL_ORPHAN_LEASE_ARCHIVED"
                        and result.get("sourceSha") == runtime and result.get("signedReads") == 3
                        and result.get("recoveredRun") == "48150674983"
                        and result.get("killSwitchSha256") == json.loads(plan)["killSwitchSha256"]
                        and all(type(result.get(k)) is int and result[k] == 0
                                for k in ("ordersSent", "cancelsSent", "positionChangesSent")),
                        "H48_RENEWAL_ORPHAN_RECEIPT_INVALID")
                print(json.dumps(result, sort_keys=True), flush=True)
            finished = True
        finally:
            try:
                remote(["/usr/bin/rm", "-f", "--", *staged])
                remote(["/usr/bin/rmdir", "--", stage])
            finally:
                if claimed:
                    end = bridge("finish_goal_release", run_id=run, outcome="success" if finished else "failure", final=False)
                    require(end.get("status") == "APPROVED", "H48_STOP8_OWNER_GOAL_NOT_RELEASED")


if __name__ == "__main__":
    try:
        main(os.environ)
    except Exception as error:
        print(safe_error(error), file=sys.stderr)
        sys.exit(1)

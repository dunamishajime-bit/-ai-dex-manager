"""Use the existing Owner bridge for the exact INJ protected V4 transaction."""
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

import disdex_v4_inj_protected_cutover as protocol
from disdex_aster_capacity_joint_approval import BUNDLE_GOAL, CHARTERS
from disdex_aster_capacity_root_action import bridge_failure_reason
from disdex_v4_scoped_certification_action import HOST, REPO, api_json, check, hash_bytes, private_write, read_regular, require, verify_runtime_ci

EXECUTOR = "disdex_v4_inj_protected_cutover.py"


def relay(argv, sign, *, mode="cutover"):
    cutover = mode == "cutover"
    expected_status = {"cutover": protocol.DONE, "reissue-evidence": protocol.LEASE_REISSUED,
                       "refresh-protected-pending": protocol.PENDING_REFRESHED}[mode]
    signed = False
    result = None
    cycles = []
    buffer = b""
    deadline = time.monotonic() + 1380
    with subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0) as process:
        try:
            with selectors.DefaultSelector() as selector:
                selector.register(process.stdout, selectors.EVENT_READ)
                while time.monotonic() < deadline:
                    if not selector.select(3):
                        continue
                    part = os.read(process.stdout.fileno(), 16384)
                    if not part:
                        break
                    buffer += part
                    require(len(buffer) < 65536, "V4_INJ_RESPONSE_TOO_LARGE")
                    while b"\n" in buffer:
                        line, buffer = buffer.split(b"\n", 1)
                        record = json.loads(line)
                        require(isinstance(record, dict) and record.get("sourceSha") == protocol.SOURCE and result is None,
                                "V4_INJ_ROOT_RESPONSE_INVALID")
                        kind = record["status"]
                        if kind == protocol.READY:
                            require(not signed, "V4_INJ_DUPLICATE_SIGNATURE_PROMPT")
                            process.stdin.write(sign().encode("ascii") + b"\n")
                            signed = True
                        elif kind == "V4_INJ_CYCLE_VERIFIED":
                            require(cutover and signed and record["cycle"] == len(cycles) + 1 and len(cycles) < 3,
                                    "V4_INJ_CYCLE_SEQUENCE_INVALID")
                            cycles.append(record)
                        elif kind == expected_status:
                            result = record
                        else:
                            require(cutover and kind == protocol.ROLLED_BACK and signed,
                                    "V4_INJ_ROOT_RESPONSE_INVALID")
                        print(json.dumps(record, sort_keys=True), flush=True)
            require(process.wait(timeout=15) == 0 and not buffer and signed and result is not None
                    and result.get("ordersEnabled") is cutover
                    and all(type(result.get(key)) is int and result[key] == 0 for key in protocol.COUNTERS),
                    "V4_INJ_ROOT_RECEIPT_INVALID")
            if mode == "reissue-evidence":
                require(not cycles and protocol.gate.SHA256_RE.fullmatch(result.get("leaseSha256", ""))
                        and type(result.get("expiresAt")) is int and result["expiresAt"] > int(time.time()),
                        "V4_INJ_EVIDENCE_LEASE_REISSUE_RECEIPT_INVALID")
                return result
            if mode == "refresh-protected-pending":
                require(not cycles and result.get("signedSnapshots") == 2
                        and type(result.get("verifiedAt")) is int and 0 <= time.time()*1000-result["verifiedAt"] <= 120_000
                        and all(protocol.gate.SHA256_RE.fullmatch(result.get(key, ""))
                                for key in ("priorSha256", "currentSha256"))
                        and result["priorSha256"] != result["currentSha256"],
                        "V4_INJ_PENDING_REFRESH_RECEIPT_INVALID")
                return result
            require(len(cycles) == 3 and type(result.get("pid")) is int and result["pid"] > 0
                    and type(result.get("producerPid")) is int and result["producerPid"] > 0
                    and all(row["pid"] == result["pid"] and row["producerPid"] == result["producerPid"] for row in cycles)
                    and result["cycles"] == [row["tickAt"] for row in cycles]
                    and result["cycles"] == sorted(set(result["cycles"])),
                    "V4_INJ_ROOT_RECEIPT_INVALID")
            return result
        finally:
            if process.poll() is None:
                process.stdin.close()
                try:
                    process.wait(timeout=100)
                except subprocess.TimeoutExpired:
                    process.terminate()
                    process.wait(timeout=15)


def execute(env):
    require(tuple(env[key] for key in ("GITHUB_REPOSITORY", "GITHUB_REF", "GITHUB_ACTOR", "GITHUB_EVENT_NAME"))
            == (REPO, "refs/heads/master", "dunamishajime-bit", "workflow_dispatch"), "V4_INJ_PROTECTED_ENVIRONMENT_REQUIRED")
    candidate = check(env["V4_INJ_CONTROL"], r"[a-f0-9]{40}", "V4_INJ_CONTROL_INVALID")
    mode = check(env["V4_INJ_MODE"], r"cutover|reissue-evidence|refresh-protected-pending", "V4_INJ_MODE_INVALID")
    cutover = mode == "cutover"
    ci = check(env["V4_INJ_CONTROL_CI"], r"[0-9]{1,20}", "V4_INJ_CONTROL_CI_INVALID")
    runtime_ci = check(env["V4_INJ_RUNTIME_CI"], r"[0-9]{1,20}", "V4_INJ_RUNTIME_CI_INVALID")
    run = check(env["GITHUB_RUN_ID"], r"[0-9]{1,20}", "V4_INJ_RUN_INVALID")
    token = env["GITHUB_TOKEN"]
    workspace = Path.cwd()
    candidate_root = workspace / "owner-plan-candidate"
    patch_root = workspace / "runtime-patch"
    require(subprocess.check_output(["git", "-C", str(candidate_root), "rev-parse", "HEAD"], text=True).strip()
            == candidate, "V4_INJ_CONTROL_CHECKOUT_MISMATCH")
    filename = {"cutover": "plan.json", "reissue-evidence": "reissue-plan.json",
                "refresh-protected-pending": "pending-refresh-plan.json"}[mode]
    raw = read_regular(candidate_root / "docs/implementation/v4-inj-protected-cutover" / filename)
    plan = json.loads(raw)
    patch = check(plan["patchSourceSha"], r"[a-f0-9]{40}", "V4_INJ_RUNTIME_INVALID")
    require(plan["schema"] == "disdex-v4-inj-protected-cutover/v1" and plan["sourceSha"] == protocol.SOURCE
            and plan["scope"] == protocol.SCOPE and plan["ordersEnabled"] is cutover
            and patch == subprocess.check_output(["git", "-C", str(patch_root), "rev-parse", "HEAD"], text=True).strip(),
            "V4_INJ_RUNTIME_CHECKOUT_MISMATCH")
    campaign = read_regular(candidate_root / "docs/implementation/goal-campaigns" / (BUNDLE_GOAL + ".json"))
    goal, charter = json.loads(campaign), CHARTERS[BUNDLE_GOAL]
    plan_digest, campaign_digest = hash_bytes(raw), hash_bytes(campaign)
    require(goal["runtimeSourceSha"] == protocol.SOURCE and goal["executionPlanSha256"] == plan_digest
            and goal["goalFingerprint"] == charter["fingerprint"] and goal["ordersEnabled"] is cutover
            and all(goal[k] == charter[k] for k in ("kind", "operation", "scope", "subject", "target")),
            "V4_INJ_CAMPAIGN_MISMATCH")
    verify_runtime_ci(token, ci, candidate)
    verify_runtime_ci(token, runtime_ci, patch)
    require(set(plan["filesSha256"]) == set(protocol.FILES) and EXECUTOR in plan["executorsSha256"]
            and len(plan["executorsSha256"]) <= 50, "V4_INJ_ARTIFACT_SET_INVALID")
    port = check(env.get("DISDEX_VPS_PORT") or "22", r"[0-9]{1,5}", "V4_INJ_PORT_INVALID")
    require(0 < int(port) < 65536 and env["DISDEX_VPS_HOST"] == HOST, "V4_INJ_HOST_MISMATCH")

    def bridge(action, **fields):
        try:
            result = api_json(f"https://{HOST}/api/system/deploy-approval", env["DISDEX_OWNER_BRIDGE"],
                              {"action": action, "goal_id": BUNDLE_GOAL, **fields})
        except HTTPError as error:
            raise ValueError("V4_INJ_" + bridge_failure_reason(error).removeprefix("CAPACITY_")) from None
        require(result.get("ok") is True, "V4_INJ_OWNER_BRIDGE_FAILED")
        return result

    approved = bridge("get_goal_status")["approval"]
    require(approved.get("status") == "APPROVED" and approved.get("goal") == charter
            and not approved.get("goalActiveClaim"), "V4_INJ_OWNER_GOAL_NOT_READY")
    claimed = False

    def sign():
        nonlocal claimed
        try:
            result = bridge("claim_goal_release", ci_run_id=ci, target_sha=candidate,
                            plan_sha256=campaign_digest, execution_plan_sha256=plan_digest,
                            run_id=run, orders_enabled=cutover)
            claimed = True
        except Exception:
            claim = bridge("get_goal_status")["approval"].get("goalActiveClaim") or {}
            claimed = claim.get("runId") == run
            raise
        require(result.get("candidateSha") == candidate and result.get("signedPlanSha256") == plan_digest
                and result.get("runId") == run and result.get("ordersEnabled") is cutover,
                "V4_INJ_OWNER_SIGNATURE_MISMATCH")
        return check(result.get("token"), r"[A-Za-z0-9+/]{1,16382}={0,2}", "V4_INJ_OWNER_TOKEN_INVALID")

    with tempfile.TemporaryDirectory(prefix="v4-inj-protected-") as directory:
        work = Path(directory)
        private_write(work / "key", env["DISDEX_VPS_KEY"])
        private_write(work / "hosts", env["DISDEX_VPS_KNOWN_HOSTS"])
        packet = {"plan.json": raw}
        for name, digest in plan["filesSha256"].items():
            payload = read_regular(patch_root / name)
            require(hash_bytes(payload) == digest, "V4_INJ_PAYLOAD_MISMATCH")
            packet[Path(name).name + ".src"] = payload
        for name, digest in plan["executorsSha256"].items():
            check(name, r"disdex_[a-z0-9_]+\.py", "V4_INJ_EXECUTOR_NAME_INVALID")
            payload = read_regular(workspace / "scripts/ops/deploy" / name)
            require(hash_bytes(payload) == digest, "V4_INJ_EXECUTOR_MISMATCH")
            require(payload == read_regular(candidate_root / "scripts/ops/deploy" / name), "V4_INJ_CONTROL_MISMATCH")
            packet[name] = payload
        for name, payload in packet.items():
            (work / name).write_bytes(payload)
            (work / name).chmod(0o400)
        options = ["-i", str(work / "key"), "-o", "IdentitiesOnly=yes", "-o", "BatchMode=yes",
                   "-o", "StrictHostKeyChecking=yes", "-o", "UserKnownHostsFile=" + str(work / "hosts"),
                   "-o", "ConnectTimeout=12"]
        destination = "root@" + HOST
        ssh = ["ssh", "-T", "-p", port, *options, destination]
        stage = subprocess.check_output([*ssh, "mktemp -d /tmp/disdex-v4-inj.XXXXXXXX"], text=True).strip()
        check(stage, r"/tmp/disdex-v4-inj\.[A-Za-z0-9]{8}", "V4_INJ_STAGE_INVALID")
        remote = [stage + "/" + name for name in packet]
        done = False
        try:
            subprocess.run(["scp", "-q", "-P", port, *options, *[str(work / p) for p in packet],
                            destination + ":" + stage + "/"], check=True, timeout=65)
            subprocess.run([*ssh, shlex.join(["chmod", "0400", *remote])], check=True, timeout=30)
            receipt = relay([*ssh, shlex.join(["python3", "-B", stage + "/" + EXECUTOR,
                                               candidate, run, ci, campaign_digest, mode])], sign, mode=mode)
            require(receipt["patchSourceSha"] == patch and receipt["holdSha256"] == plan["holdSha256"],
                    "V4_INJ_FINAL_RECEIPT_BINDING_MISMATCH")
            if mode == "refresh-protected-pending":
                require(receipt["priorSha256"] == plan["pendingBeforeSha256"], "V4_INJ_PENDING_RECEIPT_BINDING_MISMATCH")
            done = True
        finally:
            if claimed:
                result = bridge("finish_goal_release", run_id=run, outcome="success" if done else "failure", final=False)
                require(result.get("status") == "APPROVED", "V4_INJ_OWNER_PURPOSE_NOT_RELEASED")
            subprocess.run([*ssh, shlex.join(["rm", "-f", "--", *remote])], check=True, timeout=30)
            subprocess.run([*ssh, shlex.join(["rmdir", "--", stage])], check=True, timeout=30)


if __name__ == "__main__":
    try:
        execute(os.environ)
    except Exception as exc:
        name = str(exc)
        sys.exit(name if re.fullmatch(r"[A-Z][A-Z_0-9:]{3,125}", name) else "V4_INJ_PROTECTED_ACTION_FAILED")

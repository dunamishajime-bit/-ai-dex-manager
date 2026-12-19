"""Root-only temporary read-only monitor for isolated V4 TIME37 preparation."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import selectors
import shlex
import shutil
import signal
import stat
import subprocess
import sys
import time
import tempfile

from disdex_owner_approval import verify, acquire_deployment_lock


ROOT = Path("/var/lib/disdex/unified-deploy")
TRANSACTIONS = ROOT / "v4-scoped-hold/transactions"
RELEASES = Path("/home/deploy/disdex-trading/releases")
HOLD = Path("/var/lib/disdex/shared/kill-switch.json")
OLD_CERT = Path("/etc/disdex/v12-v4-production-certification.json")
UNIT_RUNTIME = Path("/run/systemd/system")
STATE_ROOT = Path("/var/lib/disdex/v12-v4/monitor")
NONCE_STATE = Path("/var/lib/disdex/shared/aster-signer-nonces")
MONITOR_TEMPLATE = "b41731c022f936dce1f4b51def50c0997a071bd3fd4d0721a2ecf5302622d350"
BROKER_TEMPLATE = "b78b0a6eee05bfdfd93e7a5414f2dc17ff8d4d7d6f61b1f3a66f9487ddfde1a3"
BUDGET_OVERLAY = {
    "disdex-aster-global-rate-budget.ts": "935d1f81b2f0aa14509da51ddd482e68e4dd97f67e9d9a41f723a01fd48ab019",
    "disdex-aster-rate-budget-policy.ts": "e74d9e051a03070e512992795166cebf0e68dc1ba570c4aaef0b3fefe815b383",
}
STOPPED_BUDGET_PRIORITY_PAIR = (
    "df6aee89bf0243cef89ee741a53858129a9647ec",
    "0d63db5d3bb1b39bbdaf29d00a0f7e921a6e408d",
)
STOPPED_PEER_REVIEW_PAIR = (
    "0d63db5d3bb1b39bbdaf29d00a0f7e921a6e408d",
    "9a9987e6c855a942212d82c1f5715346da8efb9a",
)
API_WAIT_RUNTIME = "8d871a78f3c1632678d833653d3d91b9283b8ce2"
STOPPED_IDLE_STALE_PAIR = (API_WAIT_RUNTIME, "e827bea3f1865967e3871e321a4c3c6b4e60cf37")
RECONCILED_ENTRY_PAIR = ("19a179afc7a882acf0d5fa12cf296520682a03bb",
                         "24d3bd0ccc739e02a01a1e9c1794aed7f77c1572")
RECONCILIATION_ARCHIVE = ROOT / "dd-writer-repair" / "50495178619"
LIVE_BUDGET_PROOF_TARGETS = (STOPPED_BUDGET_PRIORITY_PAIR[1], STOPPED_PEER_REVIEW_PAIR[1],
                             API_WAIT_RUNTIME, STOPPED_IDLE_STALE_PAIR[1],
                             RECONCILED_ENTRY_PAIR[0], RECONCILED_ENTRY_PAIR[1])
RECOVERED_BUDGET_DIGEST = "1bd850aee2da7844a1483b9c6848856aef16b2e9fdf7a37a6be95146c2417d65"
RECOVERED_PROXY_DIGEST = "af6a29538e31c5767842f97d4b61359aaa1dfc019d2bc5779847b0b26b2354e9"


def budget_overlays(release):
    overlays = BUDGET_OVERLAY
    if release.name in LIVE_BUDGET_PROOF_TARGETS:
        overlays = {**overlays, "disdex-aster-global-rate-budget.ts": RECOVERED_BUDGET_DIGEST}
    for name, digest in overlays.items():
        yield release / "deploy/v4-staged-overlay/files/lib" / (name + ".src"), release / "lib" / name, digest


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def safe_failure_reason(error):
    message = str(error)
    if re.fullmatch(r"V4_[A-Z0-9_]{1,110}", message):
        return message
    line = 0
    trace = error.__traceback__
    while trace is not None:
        if Path(trace.tb_frame.f_code.co_filename).resolve() == Path(__file__).resolve():
            line = trace.tb_lineno
        trace = trace.tb_next
    kind = type(error).__name__.upper()
    kind = kind if re.fullmatch(r"[A-Z]{1,40}", kind) else "ERROR"
    return "V4_ISOLATED_SESSION_FAILED_" + kind + "_L" + str(line)


def run_isolated_issuer(argv, *, cwd, env, stdin, emit, timeout=450):
    """Forward one renewal request; keep both signed tokens off stdout."""
    with tempfile.TemporaryFile() as errors:
        process = subprocess.Popen(argv, cwd=cwd, env=env, stdin=stdin,
                                   stdout=subprocess.PIPE, stderr=errors)
        receipt, renewed = None, False
        try:
            deadline = time.monotonic() + timeout
            with selectors.DefaultSelector() as selector:
                selector.register(process.stdout, selectors.EVENT_READ)
                while time.monotonic() < deadline:
                    if not selector.select(1):
                        continue
                    raw = process.stdout.readline(32769)
                    if not raw:
                        break
                    require(len(raw) <= 32768, "V4_ISOLATED_ISSUER_OUTPUT_INVALID")
                    value = json.loads(raw)
                    require(isinstance(value, dict), "V4_ISOLATED_ISSUER_OUTPUT_INVALID")
                    if value.get("status") == "V4_ISOLATED_READY_FOR_FRESH_SIGNATURE":
                        require(not renewed and set(value) == {"status"} and receipt is None,
                                "V4_ISOLATED_RENEWAL_SEQUENCE_INVALID")
                        renewed = True
                        emit(value)
                    else:
                        require(renewed and receipt is None and value.get("status") ==
                                "V4_ISOLATED_TIME37_CERTIFICATES_PREPARED", "V4_ISOLATED_ISSUER_OUTPUT_INVALID")
                        receipt = value
            if process.poll() is None and time.monotonic() >= deadline:
                raise ValueError("V4_ISOLATED_ISSUER_TIMEOUT")
            result = process.wait(timeout=10)
            if result:
                errors.seek(0)
                last = errors.read(16384).decode("utf8", errors="replace").strip().splitlines()[-1:]
                raise ValueError(last[0] if last and re.fullmatch(r"V4_[A-Z0-9_]{1,110}", last[0])
                                 else "V4_ISOLATED_ISSUER_FAILED")
            require(receipt is not None, "V4_ISOLATED_RECEIPT_INVALID")
            return receipt
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=10)
            process.stdout.close()


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def monitor_dropin(runtime):
    require(re.fullmatch(r"[a-f0-9]{40}", runtime), "V4_ISOLATED_SHA_INVALID")
    unit = f"disdex-v12-v4-monitor@{runtime}.service"
    root = STATE_ROOT / ("certificate-proof-" + runtime)
    release = RELEASES / runtime
    command = shlex.join((
        "/usr/bin/env", "V12_V4_ORDERS_ENABLED=false", "V12_V4_OPERATION_MODE=MONITOR_ONLY",
        "DISDEX_RELEASE_SHA=" + runtime, "DISDEX_RUNTIME_COMMIT_SHA=" + runtime,
        "DISDEX_RELEASE_ROOT=" + release.as_posix(), "DISDEX_RUNNER_TICK_HEARTBEAT_ROOT=" + root.as_posix(),
        "V12_V4_MONITOR_HEALTH_STATE_PATH=" + (root / "heartbeat.json").as_posix(),
        "DISDEX_ASTER_SHARED_CLOSED_BARS=true",
        "DISDEX_ASTER_SHARED_CLOSED_BARS_DIR=" + (root / "aster-confirmed-klines-v1").as_posix(),
        "DISDEX_ASTER_NONCE_STATE_DIR=" + NONCE_STATE.as_posix(),
        "DISDEX_ASTER_GLOBAL_RATE_BUDGET_PATH=/var/lib/disdex/shared/aster-rate-budget.json",
        f"DISDEX_ASTER_RATE_BUDGET_PROXY_SOCKET=/run/disdex-v4-budget-{runtime}/budget.sock",
        "/usr/bin/node", "--import", (release / "node_modules/tsx/dist/loader.mjs").as_posix(),
        "scripts/v12-v4-monitor-only-runner.ts", "--daemon",
    ))
    # Preserve the pinned template's release checks. Its shared heartbeat
    # directory is outside this service's writable namespace.
    budget_files = "".join(f"BindReadOnlyPaths={source.as_posix()}:{destination.as_posix()}\n"
                           for source, destination, _ in budget_overlays(release))
    return unit, root, ("[Service]\nRestart=no\nRuntimeMaxSec=9min\nStateDirectory=\nReadWritePaths=\n"
                        f"ReadWritePaths={NONCE_STATE.as_posix()} {root.as_posix()}\n"
                        f"{budget_files}"
                        "ExecStartPre=\n"
                        "ExecStartPre=/usr/bin/test -f /home/deploy/disdex-trading/releases/%i/.disdex-release-sha\n"
                        "ExecStartPre=/usr/bin/grep -Fxq %i /home/deploy/disdex-trading/releases/%i/.disdex-release-sha\n"
                        "ExecStartPre=/usr/bin/test -f /home/deploy/disdex-trading/releases/%i/node_modules/tsx/dist/cli.mjs\n"
                        "ExecStartPre=/usr/bin/test ! -L /home/deploy/disdex-trading/releases/%i/node_modules/tsx\n"
                        f"ExecStartPre=/usr/bin/test -w {root.as_posix()}\n"
                        f"ExecStart=\nExecStart={command}\n").encode("ascii")


def root_file(path, owners=(0,), limit=262144):
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as f:
        st = os.fstat(f.fileno())
        require(path.resolve() == path and stat.S_ISREG(st.st_mode) and st.st_uid in owners
                and not st.st_mode & 0o022 and 0 < st.st_size <= limit, "V4_ISOLATED_ROOT_FILE_INVALID")
        return f.read()


def root_dir(path):
    info = path.lstat()
    require(path.resolve() == path and stat.S_ISDIR(info.st_mode) and info.st_uid == 0
            and not info.st_mode & 0o022, "V4_ISOLATED_ROOT_DIR_INVALID")


def ctl(*args, timeout=30):
    return subprocess.check_output(["/usr/bin/systemctl", *args], text=True, timeout=timeout,
                                   stderr=subprocess.PIPE).strip()


def prop(unit, key):
    return ctl("show", unit, "-p", key, "--value")


def predecessor_state(unit, source, target):
    state, pid = (prop(unit, key) for key in ("ActiveState", "MainPID"))
    # The reviewed repair pairs may use the no-order sandbox after a code-2
    # safety stop. run_session still checks the incumbent permit and certificate.
    stopped_repair_predecessor = (
        (source, target) in {
            ("63e4c01df16e127647a73c8f11e20a4729bfd39c", "5cfbf0fbc28879b6d53b8c3b51e5d8b8276bda0f"),
            ("4c0da1a0705660d43028fbeb7575b1e9564dae6f", "feb2a1de035ec3f504049398876c28ccef6136f4"),
            ("c46ce929d783651357a63d60422bde49a42926a9", "c2ba5e184b37fb191dda508ca64a27b815f8dd49"),
            ("c2ba5e184b37fb191dda508ca64a27b815f8dd49", "802717a8986f9207257d8b724539c55c07e499e9"),
            STOPPED_BUDGET_PRIORITY_PAIR,
            STOPPED_PEER_REVIEW_PAIR,
            STOPPED_IDLE_STALE_PAIR,
            RECONCILED_ENTRY_PAIR,
        }
        and (state, pid) == ("failed", "0")
        and prop(unit, "Result") == "exit-code" and prop(unit, "ExecMainStatus") == "2"
    )
    require((state == "active" and re.fullmatch(r"[1-9][0-9]*", pid) or stopped_repair_predecessor)
            and prop(unit, "WorkingDirectory") == str(RELEASES / source), "V4_ISOLATED_CURRENT_UNIT_MISMATCH")
    return state, pid


def read_reconciled_entry_dd(deploy_uid, deploy_gid):
    path = Path("/var/lib/disdex/shared/stable4-live/dd-ledger.json")
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
        info = os.fstat(stream.fileno())
        require(path.resolve() == path and stat.S_ISREG(info.st_mode) and info.st_uid == deploy_uid
                and info.st_gid == deploy_gid and stat.S_IMODE(info.st_mode) == 0o660
                and 0 < info.st_size <= 16_000_000, "V4_ISOLATED_ENTRY_DD_FILE_UNTRUSTED")
        result = json.load(stream)
    evidence = result.get("liveEvidence", {})
    writer = prop("disdex-stable4-live-dd-writer.service", "MainPID")
    require(result.get("schema") == "stable4-cumulative-dd-ledger/v1"
            and evidence.get("source") == "SIGNED_LIVE_ACCOUNT_MTM_SINCE_BASELINE"
            and re.fullmatch(r"[1-9][0-9]*", writer) and evidence.get("writerPid") == int(writer),
            "V4_ISOLATED_ENTRY_DD_WRITER_UNVERIFIED")
    return result


def verify_reconciled_entry_predecessor(deploy_uid, deploy_gid):
    root_dir(RECONCILIATION_ARCHIVE)
    after = root_file(RECONCILIATION_ARCHIVE / "after-native.json", limit=64_000_000)
    current = root_file(Path("/var/lib/disdex/v12-v4/orders.json"), (deploy_uid,), limit=64_000_000)
    require(after == current and json.loads(after).get("releaseSha") == RECONCILED_ENTRY_PAIR[0],
            "V4_ISOLATED_ENTRY_RECONCILIATION_CHANGED")
    pending = json.loads(root_file(Path("/var/lib/disdex/shared/pending-exposure.json"), (0, deploy_uid), limit=16_000_000))
    require(pending.get("schema") == "disdex-pending-exposure/v1" and isinstance(pending.get("entries"), list)
            and all(row.get("status") == "RELEASED" for row in pending["entries"]),
            "V4_ISOLATED_ENTRY_PENDING_RESERVATION")
    dd = read_reconciled_entry_dd(deploy_uid, deploy_gid)
    updated = dd.get("state", {}).get("updatedAt")
    require(dd.get("liveEvidence", {}).get("status") == "RECONCILED" and type(updated) is int
            and 0 <= int(time.time() * 1000) - updated <= 120_000, "V4_ISOLATED_ENTRY_DD_NOT_READY")


def is_quiescent(unit):
    return (prop(unit, "ActiveState") in {"inactive", "failed"}
            and prop(unit, "MainPID") == "0" and not prop(unit, "DropInPaths"))


def stop_temporary_units(unit, broker):
    ctl("stop", unit, broker, timeout=90)
    require(all(prop(name, "MainPID") == "0" and prop(name, "ActiveState") in {"inactive", "failed"}
                for name in (unit, broker)), "V4_ISOLATED_PROCESSES_STILL_ACTIVE")


def remove_private_state(state, deploy_uid):
    info = state.lstat()
    require(state.resolve() == state and stat.S_ISDIR(info.st_mode)
            and info.st_uid == deploy_uid and not info.st_mode & 0o022, "V4_ISOLATED_STATE_CHANGED")
    shutil.rmtree(state)


def recover_temporary_session(unit, broker, state, path, dropin, templates, deploy_uid):
    """Remove only the complete, exact residue of the previous isolated run."""
    candidates = [state, path.parent, *templates]
    if not any(candidate.exists() or candidate.is_symlink() for candidate in candidates):
        return
    root_dir(path.parent)
    require(set(path.parent.iterdir()) == {path} and root_file(path) == dropin
            and all(root_file(template) == raw for template, raw in templates.items()),
            "V4_ISOLATED_UNRECOGNIZED_RESIDUE")
    require(all(prop(name, "FragmentPath") == str(UNIT_RUNTIME / name) for name in (unit, broker))
            and prop(unit, "DropInPaths") == str(path) and not prop(broker, "DropInPaths"),
            "V4_ISOLATED_RESIDUE_UNIT_MISMATCH")
    stop_temporary_units(unit, broker)
    remove_private_state(state, deploy_uid)
    for template in templates:
        template.unlink()
    path.unlink()
    path.parent.rmdir()
    ctl("daemon-reload")


def run_session(packet, target, control, token):
    import pwd

    plan_raw = root_file(packet / "plan.json")
    plan = json.loads(plan_raw)
    bundle_raw = root_file(packet / "bundle-plan.json")
    bundle = json.loads(bundle_raw)
    binding = plan["scopedHold"]
    require(plan.get("sourceSha") == target and plan.get("ordersEnabled") is False
            and plan.get("schema") == "disdex-v4-scoped-hold-issuance-plan/v2"
            and bundle.get("preparationOnly") is True and bundle.get("sourceSha") == target
            and sha(bundle_raw) == binding.get("bundlePlanSha256"),
            "V4_ISOLATED_SIGNED_PLAN_MISMATCH")
    key = ROOT / "owner-approval-public.pem"
    root_file(key)
    verify(token.decode("ascii"), key, "dunamishajime-bit/-ai-dex-manager", control, "STABLE4_SCOPED_RUNNERS",
           "dunamishajime-bit", sha(plan_raw), orders_enabled=False)
    hold_raw = root_file(HOLD, (0, 1000))
    hold = json.loads(hold_raw)
    require(sha(hold_raw) == binding["killSwitchSha256"] and hold.get("active") is True
            and hold.get("action") == "HOLD_PROTECTED" and hold.get("scope") == "GLOBAL", "V4_ISOLATED_HOLD_CHANGED")
    members = [row for row in bundle["runners"] if row.get("runner") == "V12_V4"]
    require(len(members) == 1, "V4_ISOLATED_MEMBER_MISMATCH")
    row = members[0]
    before = row["previousSourceSha"]
    require(re.fullmatch(r"[a-f0-9]{40}", before) and before != target and row["sourceSha"] == target
            and row["planSha256"] == binding["runnerPlanSha256"], "V4_ISOLATED_MEMBER_MISMATCH")
    old = f"disdex-v12-v4@{before}.service"
    old_permit = Path("/etc/disdex/runner-order-enable/V12_V4") / (before + ".order-enable.json")
    permit_raw = root_file(old_permit)
    cert_raw = root_file(OLD_CERT)
    require(sha(permit_raw) == row["previousPermitSha256"] and json.loads(permit_raw).get("ordersEnabled") is True
            and json.loads(cert_raw).get("approvedSha") == before, "V4_ISOLATED_CURRENT_AUTHORITY_MISMATCH")
    prior_runtime = predecessor_state(old, before, target)
    if (before, target) == RECONCILED_ENTRY_PAIR:
        deploy = pwd.getpwnam("deploy")
        verify_reconciled_entry_predecessor(deploy.pw_uid, deploy.pw_gid)
    release = RELEASES / target
    root_dir(release)
    require(root_file(release / ".disdex-release-sha", limit=128).strip() == target.encode(),
            "V4_ISOLATED_RELEASE_MISMATCH")
    for source, destination, expected in budget_overlays(release):
        require(sha(root_file(source)) == expected, "V4_ISOLATED_BUDGET_OVERLAY_CHANGED")
        root_file(destination)
    if target in LIVE_BUDGET_PROOF_TARGETS:
        root_proxy = release / "lib/disdex-v4-rate-budget-proxy.ts"
        preview_proxy = release / "deploy/v4-staged-overlay/files/lib/disdex-v4-rate-budget-proxy.ts.src"
        require(sha(root_file(root_proxy)) == sha(root_file(preview_proxy)) == RECOVERED_PROXY_DIGEST,
                "V4_ISOLATED_BUDGET_PROXY_CHANGED")
    root_file(packet / "disdex-v4-scoped-hold-preflight.cjs")
    unit, state, dropin = monitor_dropin(target)
    broker = f"disdex-v4-rate-budget-broker@{target}.service"
    templates = {
        UNIT_RUNTIME / unit: root_file(release / "deploy/systemd/disdex-v12-v4-monitor@.service"),
        UNIT_RUNTIME / broker: root_file(release / "ops/systemd/disdex-v4-rate-budget-broker@.service"),
    }
    require(sha(templates[UNIT_RUNTIME / unit]) == MONITOR_TEMPLATE
            and sha(templates[UNIT_RUNTIME / broker]) == BROKER_TEMPLATE, "V4_ISOLATED_TEMPLATE_CHANGED")
    root_dir(UNIT_RUNTIME)
    require(STATE_ROOT.resolve() == STATE_ROOT, "V4_ISOLATED_STATE_CHANGED")
    deploy = pwd.getpwnam("deploy")
    dropdir = UNIT_RUNTIME / (unit + ".d")
    path = dropdir / "90-aster-isolated-certificate.conf"
    recover_temporary_session(unit, broker, state, path, dropin, templates, deploy.pw_uid)
    require(all(is_quiescent(name) for name in (unit, broker)), "V4_ISOLATED_UNIT_ALREADY_ACTIVE")
    dropdir.mkdir(mode=0o755)
    token_path = packet / "owner.token"
    started = False
    state_created = False
    token_created = False
    installed = []
    try:
        with os.fdopen(os.open(token_path, os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_WRONLY, 0o600), "wb") as f:
            token_created = True
            f.write(token)
        state.mkdir(mode=0o750)
        state_created = True
        os.chown(state, deploy.pw_uid, deploy.pw_gid, follow_symlinks=False)
        with os.fdopen(os.open(path, os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_WRONLY, 0o444), "wb") as f:
            f.write(dropin)
        for template, raw in templates.items():
            with os.fdopen(os.open(template, os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_WRONLY, 0o444), "wb") as f:
                installed.append(template)
                f.write(raw)
        ctl("daemon-reload")
        require(all(prop(name, "FragmentPath") == str(UNIT_RUNTIME / name) for name in (unit,broker))
                and prop(unit,"DropInPaths") == str(path) and not prop(broker,"DropInPaths"),
                "V4_ISOLATED_TEMPLATE_NOT_EFFECTIVE")
        proof_started_at = time.time_ns() // 1_000_000
        started = True
        ctl("start", unit)
        receipt = run_isolated_issuer(
            ["/usr/bin/node", "--import", str(release / "node_modules/tsx/dist/loader.mjs"),
             str(packet / "disdex-v4-scoped-hold-preflight.cjs"), "--prepare-isolated-certificates",
             target, control, packet.name],
            cwd=release, env={**os.environ, "NODE_PATH": str(release / "node_modules"),
                              "DISDEX_V4_ISOLATED_PROOF_STARTED_AT_MS": str(proof_started_at)},
            stdin=sys.stdin.buffer, emit=lambda value: print(json.dumps(value), flush=True),
        )
        require(receipt.get("status") == "V4_ISOLATED_TIME37_CERTIFICATES_PREPARED"
                and receipt.get("sourceSha") == target and receipt.get("liveCertificatePublished") is False,
                "V4_ISOLATED_RECEIPT_INVALID")
    finally:
        if token_created:
            token_path.unlink()
        if started:
            stop_temporary_units(unit, broker)
        for template in installed:
            require(root_file(template) == templates[template], "V4_ISOLATED_TEMPLATE_CHANGED")
            template.unlink()
        path.unlink(missing_ok=True)
        dropdir.rmdir()
        ctl("daemon-reload")
        if state_created:
            remove_private_state(state, deploy.pw_uid)
    require(predecessor_state(old, before, target) == prior_runtime
            and root_file(old_permit) == permit_raw and root_file(OLD_CERT) == cert_raw
            and root_file(HOLD,(0,1000)) == hold_raw, "V4_ISOLATED_CURRENT_AUTHORITY_CHANGED")
    return receipt


if __name__ == "__main__":
    import fcntl

    try:
        packet_id,target,control = sys.argv[1:]
        require(os.geteuid() == 0 and re.fullmatch(r"[a-f0-9]{32}",packet_id)
                and all(re.fullmatch(r"[a-f0-9]{40}",s) for s in (target,control)), "V4_ISOLATED_ROOT_REQUIRED")
        packet = TRANSACTIONS / packet_id
        root_dir(packet)
        token = sys.stdin.buffer.readline(16385).strip()
        require(0 < len(token) <= 16384, "V4_ISOLATED_TOKEN_INVALID")
        def interrupted(_signum,_frame):
            raise RuntimeError("V4_ISOLATED_INTERRUPTED")
        for sig in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
            signal.signal(sig, interrupted)
        lock = ROOT / "deployment-execution.lock"
        with os.fdopen(os.open(lock, os.O_RDONLY | os.O_NOFOLLOW), "rb") as f:
            info = os.fstat(f.fileno())
            require(stat.S_ISREG(info.st_mode) and info.st_uid == 0 and not info.st_mode & 0o022,
                    "V4_ISOLATED_DEPLOYMENT_LOCK_INVALID")
            try:
                acquire_deployment_lock(f.fileno(), shared=True)
            except TimeoutError:
                raise ValueError("V4_ISOLATED_DEPLOYMENT_LOCK_BUSY") from None
            print(json.dumps(run_session(packet,target,control,token),sort_keys=True),flush=True)
    except (ValueError, OSError, RuntimeError, subprocess.SubprocessError, KeyError) as exc:
        sys.exit(safe_failure_reason(exc))

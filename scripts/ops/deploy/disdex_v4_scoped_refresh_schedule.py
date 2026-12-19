"""Root scheduler for the already-issued, SHA-bound no-order V4 refresh lease."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import time


SERVICE_SHA256 = "3f38a35c6bb5917bdc2c2f0f8a35a5e1e4c4dc038e699a9a5388e2a23f2a0f3f"
TIMER_SHA256 = "dd9253f8e8710151085715cbb50062abdb798a42ea1e35869824caf7128d535b"
HOLD = Path("/var/lib/disdex/shared/kill-switch.json")
EVIDENCE = Path("/etc/disdex/v12-v4-evidence")
CERTIFICATE = Path("/etc/disdex/v12-v4-production-certification.json")
SYSTEMD = Path("/etc/systemd/system")
PERMIT_ROOT = Path("/etc/disdex/runner-order-enable")
BUDGET_PRIORITY_RELEASE = "0d63db5d3bb1b39bbdaf29d00a0f7e921a6e408d"
PEER_REVIEW_RELEASE = "9a9987e6c855a942212d82c1f5715346da8efb9a"
API_WAIT_REDUCTION_RELEASE = "8d871a78f3c1632678d833653d3d91b9283b8ce2"
IDLE_STALE_RECOVERY_RELEASE = "e827bea3f1865967e3871e321a4c3c6b4e60cf37"
ENTRY_HOLD_RECOVERY_RELEASE = "19a179afc7a882acf0d5fa12cf296520682a03bb"
ENTRY_ROUNDTRIP_RECOVERY_RELEASE = "24d3bd0ccc739e02a01a1e9c1794aed7f77c1572"
CAPACITY_V4_RELEASES = {
    BUDGET_PRIORITY_RELEASE,
    PEER_REVIEW_RELEASE,
    API_WAIT_REDUCTION_RELEASE,
    IDLE_STALE_RECOVERY_RELEASE,
    ENTRY_HOLD_RECOVERY_RELEASE,
    ENTRY_ROUNDTRIP_RECOVERY_RELEASE,
    "802717a8986f9207257d8b724539c55c07e499e9",
    "df6aee89bf0243cef89ee741a53858129a9647ec",
    "c2ba5e184b37fb191dda508ca64a27b815f8dd49",
    "63e4c01df16e127647a73c8f11e20a4729bfd39c",
    "5cfbf0fbc28879b6d53b8c3b51e5d8b8276bda0f",
    "4c0da1a0705660d43028fbeb7575b1e9564dae6f",
    "feb2a1de035ec3f504049398876c28ccef6136f4",
    "c46ce929d783651357a63d60422bde49a42926a9",
    "3fd9e3e3016354facec69da6e8aa6bda0880889c",  # V4 active peer-settlement release; exactly this SHA
}
CAPACITY_REFRESH_ENTRY = "969d8621b6d054216dd90c63905e78b1d664b0369e2eb4f3f8d6ba882e4b46f5"
CAPACITY_REFRESH_FILES = {
    "lib/disdex-aster-global-rate-budget.ts": "935d1f81b2f0aa14509da51ddd482e68e4dd97f67e9d9a41f723a01fd48ab019",
    "lib/disdex-aster-rate-budget-policy.ts": "e74d9e051a03070e512992795166cebf0e68dc1ba570c4aaef0b3fefe815b383",
}


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def root_file(path, allowed_uids=(0,)):
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as f:
        metadata = os.fstat(f.fileno())
        require(stat.S_ISREG(metadata.st_mode) and metadata.st_uid in allowed_uids
                and not metadata.st_mode & 0o022 and 0 < metadata.st_size <= 1048576, "V4_REFRESH_ROOT_FILE_INVALID")
        return f.read()


def timer_bytes(original):
    require(sha(original) == TIMER_SHA256, "V4_REFRESH_TIMER_TEMPLATE_MISMATCH")
    # The runtime rejects refresh commits 15 minutes old. Leave room for load
    # and a missed refresh instead of scheduling at the expiry boundary.
    return original.replace(b"OnUnitActiveSec=15min", b"OnUnitActiveSec=5min").replace(
        b"RandomizedDelaySec=30s", b"RandomizedDelaySec=10s")


def service_unit_bytes(original):
    require(sha(original) == SERVICE_SHA256, "V4_REFRESH_SERVICE_TEMPLATE_MISMATCH")
    # The deployed Aster client serializes GETs in the shared rate budget.
    # Its lock directory and atomic replacements are siblings of the JSON file.
    baseline = b"ReadWritePaths=/run/disdex-v4-evidence-refresh /etc/disdex/v12-v4-evidence /var/lib/disdex/unified-deploy/v4-evidence\n"
    capability = b"CapabilityBoundingSet=CAP_DAC_READ_SEARCH\n"
    require(original.count(baseline) == original.count(capability) == 1, "V4_REFRESH_SERVICE_DIRECTIVES_UNEXPECTED")
    protections = (b"ReadOnlyPaths=/var/lib/disdex/shared/kill-switch.json /var/lib/disdex/shared/crypto-daily-risk.json "
                   b"/var/lib/disdex/shared/margin-risk /var/lib/disdex/shared/pending-exposure.json "
                   b"-/var/lib/disdex/shared/account-order.lock\n")
    return original.replace(baseline, baseline.rstrip(b"\n") + b" /var/lib/disdex/shared\n" + protections).replace(
        capability, b"CapabilityBoundingSet=CAP_DAC_READ_SEARCH CAP_CHOWN CAP_FOWNER\n")


def refresh_units_for_release(release):
    names = ("disdex-v4-dynamic-evidence-refresh@.service", "disdex-v4-dynamic-evidence-refresh@.timer")
    original_service, original_timer = (root_file(release / "ops/systemd" / name) for name in names)
    service, timer = service_unit_bytes(original_service), timer_bytes(original_timer)
    if release.name not in CAPACITY_V4_RELEASES:
        return service, timer
    require(sha(root_file(release / "scripts/ops/root/disdex-v4-dynamic-evidence-refresh.ts"))
            == CAPACITY_REFRESH_ENTRY, "V4_REFRESH_CAPACITY_ENTRY_CHANGED")
    staged = release / "deploy/v4-staged-overlay/files"
    checksums = CAPACITY_REFRESH_FILES
    if release.name in (BUDGET_PRIORITY_RELEASE, PEER_REVIEW_RELEASE, API_WAIT_REDUCTION_RELEASE,
                         IDLE_STALE_RECOVERY_RELEASE, ENTRY_HOLD_RECOVERY_RELEASE, ENTRY_ROUNDTRIP_RECOVERY_RELEASE):
        checksums = {**checksums, "lib/disdex-aster-global-rate-budget.ts":
                     "1bd850aee2da7844a1483b9c6848856aef16b2e9fdf7a37a6be95146c2417d65"}
    mounts = []
    for relative, checksum in checksums.items():
        source = staged / (relative + ".src")
        require(sha(root_file(source)) == checksum, "V4_REFRESH_CAPACITY_OVERLAY_CHANGED")
        mounts.append(f"BindReadOnlyPaths={source.as_posix()}:{(release / relative).as_posix()}\n")
    require(service.count(b"[Service]\n") == 1, "V4_REFRESH_SERVICE_DIRECTIVES_UNEXPECTED")
    service = service.replace(b"[Service]\n", b"[Service]\n" + "".join(mounts).encode("ascii"))
    return service, timer


def ctl(*args):
    return subprocess.check_output(["/usr/bin/systemctl", *args], text=True, timeout=100, stderr=subprocess.PIPE).strip()


def assert_root_mask(unit):
    path = SYSTEMD / unit
    metadata = path.lstat()
    require(stat.S_ISLNK(metadata.st_mode) and metadata.st_uid == 0 and os.readlink(path) == "/dev/null"
            and ctl("show", unit, "-p", "LoadState", "--value") == "masked"
            and ctl("show", unit, "-p", "UnitFileState", "--value") == "masked"
            and ctl("show", unit, "-p", "MainPID", "--value") == "0",
            "V4_RETIRE_REFRESH_OLD_RUNNER_NOT_ROOT_MASKED")


def authority_paths(source, binding):
    bundle = binding.get("bundlePlanSha256", "")
    require(re.fullmatch(r"[a-f0-9]{64}", bundle), "V4_RETIRE_REFRESH_BUNDLE_INVALID")
    return (PERMIT_ROOT / "V12_V4" / (source + ".order-enable.json"),
            PERMIT_ROOT / "bundles" / (bundle + ".active.json"))


def retiring_authority(source, unit, binding, plan):
    permit_path, bundle_path = authority_paths(source, binding)
    if not any(path.exists() or path.is_symlink() for path in (permit_path, bundle_path)):
        return {}
    # The previous activation is still used by the other five Runners. Only
    # retire this timer when Root has already made the old V4 unit unstartable.
    require(plan.get("schema") == "disdex-v4-scoped-hold-issuance-plan/v3",
            "V4_RETIRE_REFRESH_ORDER_AUTHORITY_PRESENT")
    assert_root_mask(unit)
    saved = {path: root_file(path) for path in (permit_path, bundle_path)}
    permit, activation = (json.loads(saved[path]) for path in (permit_path, bundle_path))
    child = binding.get("runnerPlanSha256")
    bundle = binding["bundlePlanSha256"]
    hold = binding["killSwitchSha256"]
    require(permit.get("schema") == "disdex-runner-scoped-order-permit/v2"
            and permit.get("approvedSha") == source and permit.get("runner") == permit.get("scope") == "V12_V4"
            and permit.get("ordersEnabled") is True and permit.get("planSha256") == child
            and permit.get("bundleActivationPlanSha256") == bundle
            and activation.get("schema") == "disdex-runner-bundle-activation/v1"
            and activation.get("active") is True and activation.get("executionPlanSha256") == bundle
            and permit.get("killSwitchSha256") == activation.get("killSwitchSha256") == hold
            and isinstance(permit.get("approvalId"), str) and permit["approvalId"] == activation.get("approvalId")
            and {"runner": "V12_V4", "sourceSha": source, "planSha256": child} in activation.get("runners", []),
            "V4_RETIRE_REFRESH_OLD_AUTHORITY_MISMATCH")
    return saved


def retire_superseded_refresh(runtime, plan, certificate):
    """Drain the retired monitor's evidence writer before signing new predecessor bytes."""
    old = certificate.get("approvedSha")
    prior_binding = certificate.get("scopedHold") or {}
    next_binding = plan.get("scopedHold") or {}
    # The canonical shared file is owned by the existing deploy writer.
    # Permit that owner solely for this digest-bound read of HOLD.
    hold_raw = root_file(HOLD, (0, 1000))
    hold = json.loads(hold_raw)
    require(isinstance(old, str) and re.fullmatch(r"[a-f0-9]{40}", old) and old != runtime
            and certificate.get("schema") == "disdex-v12-v4-production-certification/v5"
            and plan.get("sourceSha") == runtime and plan.get("ordersEnabled") is False
            and hold.get("scope") == "GLOBAL" and hold.get("action") == "HOLD_PROTECTED"
            and hold.get("active") is True
            and sha(hold_raw) == prior_binding.get("killSwitchSha256") == next_binding.get("killSwitchSha256"),
            "V4_RETIRE_REFRESH_SOURCE_OR_HOLD_MISMATCH")
    require(not any(path.exists() or path.is_symlink() for path in authority_paths(runtime, next_binding)),
            "V4_RETIRE_REFRESH_ORDER_AUTHORITY_PRESENT")
    old_runner = f"disdex-v12-v4@{old}.service"
    new_runner = f"disdex-v12-v4@{runtime}.service"
    old_authority = retiring_authority(old, old_runner, prior_binding, plan)
    require(ctl("show", old_runner, "-p", "MainPID", "--value") == "0",
            "V4_RETIRE_REFRESH_OLD_RUNNER_STILL_ACTIVE")
    pid = ctl("show", new_runner, "-p", "MainPID", "--value")
    require(re.fullmatch(r"[1-9][0-9]*", pid)
            and ctl("show", new_runner, "-p", "WorkingDirectory", "--value") == "/home/deploy/disdex-trading/releases/" + runtime,
            "V4_RETIRE_REFRESH_TARGET_MONITOR_NOT_ACTIVE")
    environ = (Path("/proc") / pid / "environ").read_bytes().split(b"\0")
    for name, value in ((b"V12_V4_OPERATION_MODE", b"MONITOR_ONLY"), (b"V12_V4_ORDERS_ENABLED", b"false")):
        require([row for row in environ if row.startswith(name + b"=")] == [name + b"=" + value],
                "V4_RETIRE_REFRESH_TARGET_ORDER_MODE_INVALID")
    timer = f"disdex-v4-dynamic-evidence-refresh@{old}.timer"
    service = f"disdex-v4-dynamic-evidence-refresh@{old}.service"
    old_service, old_timer = refresh_units_for_release(Path("/home/deploy/disdex-trading/releases") / old)
    for unit, installed_bytes in ((timer, old_timer), (service, old_service)):
        require(ctl("show", unit, "-p", "FragmentPath", "--value") == str(SYSTEMD / unit)
                and not ctl("show", unit, "-p", "DropInPaths", "--value")
                and root_file(SYSTEMD / unit) == installed_bytes,
                "V4_RETIRE_REFRESH_EFFECTIVE_UNIT_UNTRUSTED")
    require(ctl("show", new_runner, "-p", "MainPID", "--value") == pid and root_file(HOLD, (0, 1000)) == hold_raw
            and retiring_authority(old, old_runner, prior_binding, plan) == old_authority,
            "V4_RETIRE_REFRESH_TARGET_CHANGED")
    ctl("disable", "--now", timer)
    deadline = time.monotonic() + 55
    while ctl("show", service, "-p", "ActiveState", "--value") in ("active", "activating", "deactivating"):
        require(time.monotonic() < deadline, "V4_RETIRE_REFRESH_DRAIN_TIMEOUT")
        time.sleep(1)
    require(ctl("show", timer, "-p", "ActiveState", "--value") == "inactive"
            and root_file(HOLD, (0, 1000)) == hold_raw
            and retiring_authority(old, old_runner, prior_binding, plan) == old_authority,
            "V4_RETIRE_REFRESH_READBACK_FAILED")
    print(json.dumps({"status":"V4_SUPERSEDED_REFRESH_RETIRED","sourceSha":runtime,"retiredSourceSha":old,
                      "ordersEnabled":False,"ordersSent":0,"cancelsSent":0,"positionChangesSent":0}))


def main(packet_text, runtime, mode="arm-refresh"):
    require(os.geteuid() == 0 and re.fullmatch(r"[a-f0-9]{40}", runtime), "V4_REFRESH_ROOT_RUNTIME_REQUIRED")
    require(re.fullmatch(r"/var/lib/disdex/unified-deploy/v4-scoped-hold/transactions/[a-f0-9]{32}", packet_text),
            "V4_REFRESH_PACKET_PATH_INVALID")
    packet = Path(packet_text)
    raw = root_file(packet / "plan.json")
    plan = json.loads(raw)
    binding = plan.get("scopedHold")
    certificate = json.loads(root_file(CERTIFICATE))
    if mode == "retire-superseded-refresh":
        return retire_superseded_refresh(runtime, plan, certificate)
    require(mode == "arm-refresh", "V4_REFRESH_MODE_INVALID")
    lease = json.loads(root_file(Path("/var/lib/disdex/unified-deploy/refresh-leases/v4") / (runtime + ".json")))
    time37 = json.loads(root_file(Path("/etc/disdex/v12-v4-time-stop-approvals") / (runtime + ".json")))
    permit = Path("/etc/disdex/runner-order-enable/V12_V4") / (runtime + ".order-enable.json")
    bundle_activation = Path("/etc/disdex/runner-order-enable/bundles") / (binding["bundlePlanSha256"] + ".active.json")
    require(plan.get("ordersEnabled") is False and plan.get("sourceSha") == runtime
            and certificate.get("schema") == "disdex-v12-v4-production-certification/v5"
            and time37.get("routeCount") == 37
            and all(item.get("approvedSha") == runtime for item in (certificate, lease, time37))
            and certificate.get("scopedHold") == lease.get("scopedHold") == binding
            and lease.get("planSha256") == sha(raw) and lease.get("ordersEnabled") is False
            and lease.get("expiresAt", 0) > time.time() + 900, "V4_REFRESH_ISSUED_CERTIFICATES_REQUIRED")
    held = HOLD.read_bytes()
    require(sha(held) == binding["killSwitchSha256"] and json.loads(held).get("active") is True
            and not any(p.exists() or p.is_symlink() for p in (permit, bundle_activation)), "V4_REFRESH_ORDER_AUTHORITY_CONFLICT")
    evidence_meta = EVIDENCE.lstat()
    require(stat.S_ISDIR(evidence_meta.st_mode) and evidence_meta.st_uid == 0
            and not evidence_meta.st_mode & 0o027, "V4_REFRESH_EVIDENCE_DIRECTORY_INSECURE")
    release = Path("/home/deploy/disdex-trading/releases") / runtime
    service = f"disdex-v4-dynamic-evidence-refresh@{runtime}.service"
    timer = f"disdex-v4-dynamic-evidence-refresh@{runtime}.timer"
    service_bytes, timer_content = refresh_units_for_release(release)
    require(ctl("is-active", f"disdex-v4-rate-budget-broker@{runtime}.service") == "active", "V4_REFRESH_BROKER_INACTIVE")
    require(not ctl("list-units", "--state=active,activating", "--plain", "--no-legend", "disdex-v4-dynamic-evidence-refresh@*.timer"),
            "V4_REFRESH_TIMER_ALREADY_ACTIVE")
    initial_commit = root_file(EVIDENCE / "refresh-commit.json")
    installed = {}
    enabled = False
    try:
        for unit, content in ((service, service_bytes), (timer, timer_content)):
            path = SYSTEMD / unit
            with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o644), "wb") as f:
                installed[path] = content
                f.write(content)
                f.flush()
                os.fsync(f.fileno())
        ctl("daemon-reload")
        for unit in (service, timer):
            require(ctl("show", unit, "-p", "FragmentPath", "--value") == str(SYSTEMD / unit)
                    and not ctl("show", unit, "-p", "DropInPaths", "--value"), "V4_REFRESH_EFFECTIVE_UNIT_UNTRUSTED")
        ctl("start", service)
        renewed = root_file(EVIDENCE / "refresh-commit.json")
        commit = json.loads(renewed)
        require(renewed != initial_commit and commit.get("sha") == runtime
                and commit.get("planSha256") == sha(raw) and commit.get("ordersEnabled") is False
                and HOLD.read_bytes() == held, "V4_REFRESH_SIGNED_READBACK_BLOCKED")
        enabled = True
        ctl("enable", "--now", timer)
        require(ctl("is-active", timer) == "active" and HOLD.read_bytes() == held, "V4_REFRESH_TIMER_NOT_ACTIVE")
    except Exception:
        if enabled:
            ctl("disable", "--now", timer)
        for path, expected in installed.items():
            if root_file(path) == expected:
                path.unlink()
        if installed:
            ctl("daemon-reload")
        raise
    print(json.dumps({"status":"V4_SCOPED_REFRESH_SCHEDULE_ACTIVE","sourceSha":runtime,
                      "timer":timer,"ordersEnabled":False,"ordersSent":0,"cancelsSent":0,"positionChangesSent":0}))


if __name__ == "__main__":
    try:
        main(*sys.argv[1:])
    except Exception as error:
        message = str(error)
        print(message if re.fullmatch(r"V4_[A-Z_0-9]{3,100}", message) else "V4_SCOPED_REFRESH_SCHEDULE_BLOCKED", file=sys.stderr)
        sys.exit(1)

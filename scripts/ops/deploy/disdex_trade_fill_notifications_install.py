#!/usr/bin/env python3
"""Install a separate notification runtime; never change trading services or state."""
from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import subprocess
import tarfile
import time
import uuid

TRADING = Path("/home/deploy/disdex-trading")
OPS = Path("/var/lib/disdex/unified-deploy")
BOOT = OPS / "stable4-pinned-boot-restore"
SHARED = Path("/var/lib/disdex/shared")
QUEUE = SHARED / "trade-fill-notifications"
SYSTEMD = Path("/etc/systemd/system")
PINS = Path("/etc/disdex/runner-pins.json")
NOTIFIER = "disdex-trade-fill-notifier"
RECOVERY = "disdex-trade-fill-recovery"
OVERRIDE = SYSTEMD / (NOTIFIER + ".service.d/~~~~trade-fill-recovery.conf")
BOOT_BLOB = "937bdb9c9043061d22a43a6d16c03c1374b38e21"
BASELINE = 1796910085814
UPGRADE_FROM = "0fe37da7210bf26df611807e824b0f1533cace8e"
RETAINED_CONSUMER = "39858ccd580aa76830e37ef91f029e2a784fbd76"
CONFIG = "config/trade-fill-recovery.production.json"
LEGACY_RECOVERY_OVERRIDE_NAME = "20-current-v4.conf"
LEGACY_RECOVERY_OVERRIDE_SHA = "ce8cc9818bde550d48ccce7013019563131879f9baae199c9511cc48b3220037"
LEGACY_RECOVERY_CONFIG = Path("/etc/disdex/trade-fill-recovery-v4-20261210.json")
LEGACY_RECOVERY_CONFIG_SHA = "9f9bbac46758379cc0ae2d0a4b828fc1d2fd73c12893f8e2c2c99e2da2776d25"
REQUIRED = frozenset((CONFIG, "package.json", "package-lock.json", "tsconfig.json",
    "lib/trade-fill-notification.ts", "lib/trade-fill-recovery.ts", "lib/trade-fill-recovery-worker.ts",
    "lib/aster-v3-client.ts", "lib/aster-shared-nonce.ts",
    "scripts/ops/root/disdex-trade-fill-notifier.ts", "scripts/ops/root/disdex-trade-fill-recovery.ts"))
EXTRA = frozenset(("tsconfig.trade-fill-notifications.json", "scripts/ops/deploy/disdex_trade_fill_notifications_install.py"))


def require(value, reason):
    if not value:
        raise RuntimeError("NOTIFICATION_" + reason)


def protected(path, directory=False):
    info = path.lstat()
    require((stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode))
            and info.st_uid == 0 and not info.st_mode & 0o022, "UNTRUSTED_ARTIFACT")


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def command(args, timeout=35, cwd=None):
    result = subprocess.run(args, capture_output=True, text=True, timeout=timeout, cwd=cwd)
    require(result.returncode == 0, "COMMAND_FAILED")
    return result.stdout.strip()


def systemctl(*args, timeout=35):
    return command(["/usr/bin/systemctl", *args], timeout)


def properties(unit, fields):
    output = systemctl("show", unit, "-p", ",".join(fields))
    return dict(line.split("=", 1) for line in output.splitlines() if "=" in line)


def snapshot(expected_boot):
    protected(BOOT / "plan.json")
    require(digest(BOOT / "plan.json") == expected_boot, "BOOT_PLAN_CHANGED")
    plan = json.loads((BOOT / "plan.json").read_bytes())
    require(len(plan["runners"]) == 7, "RUNNER_SCOPE")
    files = {str(BOOT / "plan.json"), str(PINS), str(SHARED / "kill-switch.json")}
    units = {}
    fields = ("ActiveState", "SubState", "MainPID", "NRestarts", "WorkingDirectory", "UnitFileState",
              "FragmentPath", "DropInPaths", "NeedDaemonReload", "ExecMainStartTimestampMonotonic")
    for row in plan["runners"]:
        state = properties(row["unit"], fields)
        require(state["ActiveState"] == "active" and state["SubState"] == "running"
                and int(state["MainPID"]) > 0 and state["NeedDaemonReload"] == "no", "RUNNER_NOT_STABLE")
        require(state["WorkingDirectory"] == str(TRADING / "releases" / row["sha"]), "RUNNER_SOURCE_CHANGED")
        units[row["unit"]] = state
        files.update(dict(row["artifacts"]))
        files.update(state["DropInPaths"].split())
        files.add(state["FragmentPath"])
    hashes = {p: {"sha256": digest(Path(p)), "mode": stat.S_IMODE(Path(p).lstat().st_mode),
                  "uid": Path(p).lstat().st_uid, "gid": Path(p).lstat().st_gid} for p in sorted(files)}
    return {"units": units, "artifacts": hashes,
            "current": str((TRADING / "current").resolve(strict=True)),
            "previous": str((TRADING / "previous").resolve(strict=True))}


def signed_preflight():
    script = BOOT / "restore.py"
    protected(script)
    raw = script.read_bytes().replace(b"\r\n", b"\n")
    require(hashlib.sha1(b"blob " + str(len(raw)).encode() + b"\0" + raw).hexdigest() == BOOT_BLOB,
            "BOOT_PREFLIGHT_SOURCE_CHANGED")
    output = command(["/usr/bin/python3", "-B", str(script), "--mode", "preflight", "--plan", str(BOOT / "plan.json")], 70)
    reports = [json.loads(line) for line in output.splitlines() if line.startswith("{")]
    require(any(x.get("phase") == "PREFLIGHT_PASS" and x.get("mode") == "preflight" and x.get("runners") == 7
                for x in reports), "SIGNED_PREFLIGHT_NOT_CONFIRMED")


def validate_members(archive):
    members = archive.getmembers()
    require(len(members) <= 5000 and sum(m.size for m in members) <= 100 * 1024 * 1024, "ARCHIVE_LIMIT")
    names = set()
    for item in members:
        name = item.name.rstrip("/")
        path = PurePosixPath(name)
        require(name and not path.is_absolute() and ".." not in path.parts and "\\" not in name
                and str(path) == name and name not in names, "ARCHIVE_PATH")
        names.add(name)
        require(item.isdir() or item.isreg(), "ARCHIVE_LINK_OR_DEVICE")
        if item.isreg():
            require(name.startswith("lib/") or name in REQUIRED | EXTRA, "ARCHIVE_SCOPE")
        else:
            require(name == "lib" or name.startswith("lib/") or
                    any(p.startswith(name + "/") for p in REQUIRED | EXTRA), "ARCHIVE_SCOPE")
    require(REQUIRED <= {m.name for m in members if m.isreg()}, "ARCHIVE_REQUIRED_FILE")
    return members


def atomic_write(path, content, mode=0o644):
    path.parent.mkdir(mode=0o755, parents=True, exist_ok=True)
    protected(path.parent, directory=True)
    require(not path.is_symlink(), "CONFIG_SYMLINK")
    temporary = path.with_name(".notification-" + uuid.uuid4().hex)
    try:
        with temporary.open("xb") as handle:
            handle.write(content)
            handle.flush()
            os.fchmod(handle.fileno(), mode)
            os.fsync(handle.fileno())
        os.replace(temporary, path)
        directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        temporary.unlink(missing_ok=True)


def dependency_runtime():
    node = next((Path(p) for p in ("/usr/bin/node", "/usr/local/bin/node") if Path(p).exists()), None)
    require(node is not None, "NODE_MISSING")
    protected(node.resolve())
    require(int(command([str(node), "--version"]).lstrip("v").split(".")[0]) >= 20, "NODE_VERSION")
    deps = (TRADING / "current" / "node_modules").resolve(strict=True)
    require(deps.is_dir() and deps.is_relative_to(TRADING), "DEPENDENCY_PATH")
    for name in ("tsx/dist/cli.mjs", "viem/package.json", "nodemailer/package.json", "@sendgrid/mail/package.json"):
        require((deps / name).is_file(), "DEPENDENCY_MISSING")
        command(["/usr/sbin/runuser", "-u", "deploy", "--", "/usr/bin/test", "-r", str(deps / name)])
    return node, deps


def service_files(release, node):
    tsx = release / "node_modules/tsx/dist/cli.mjs"
    entry = release / "scripts/ops/root/disdex-trade-fill-recovery.ts"
    recovery = f"""[Unit]
Description=Read-only owned-order fill notification recovery
After=network-online.target
[Service]
Type=oneshot
User=deploy
Group=deploy
UMask=0077
WorkingDirectory={release}
EnvironmentFile=/etc/disdex/disdex-v12-aster-credentials.env
Environment=DISDEX_ASTER_GLOBAL_RATE_BUDGET_PATH={SHARED}/aster-rate-budget.json
Environment=DISDEX_ASTER_GLOBAL_MIN_INTERVAL_MS=50
Environment=DISDEX_ASTER_GLOBAL_MAX_QUEUE_MS=1000
Environment=DISDEX_ASTER_NONCE_STATE_DIR={SHARED}/aster-signer-nonces
ExecStart=/usr/bin/flock -n {QUEUE}/recovery.lock {node} {tsx} {entry} --config {release / CONFIG} --once
TimeoutStartSec=55
Nice=10
IOSchedulingClass=idle
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=strict
ProtectHome=read-only
ReadWritePaths={SHARED}
ReadOnlyPaths={SHARED}/kill-switch.json
"""
    timer = f"""[Unit]
Description=Check owned order fills for notification recovery
[Timer]
OnBootSec=45
OnUnitInactiveSec=30
RandomizedDelaySec=2
AccuracySec=1
Persistent=true
Unit={RECOVERY}.service
[Install]
WantedBy=timers.target
"""
    notifier = f"[Service]\nWorkingDirectory={release}\nExecStart=\nExecStart={node} {tsx} {release}/scripts/ops/root/disdex-trade-fill-notifier.ts\n"
    return {OVERRIDE: notifier.encode(), SYSTEMD / (RECOVERY + ".service"): recovery.encode(),
            SYSTEMD / (RECOVERY + ".timer"): timer.encode()}


def wait_inactive(unit, seconds=60):
    deadline = time.monotonic() + seconds
    while properties(unit, ("ActiveState",))["ActiveState"] not in ("inactive", "failed"):
        require(time.monotonic() < deadline, "NOTIFICATION_SERVICE_BUSY")
        time.sleep(0.5)


def legacy_recovery_override(dropins):
    path = dropins / LEGACY_RECOVERY_OVERRIDE_NAME
    protected(path)
    protected(LEGACY_RECOVERY_CONFIG)
    require(digest(path) == LEGACY_RECOVERY_OVERRIDE_SHA
            and stat.S_IMODE(path.lstat().st_mode) == 0o644
            and digest(LEGACY_RECOVERY_CONFIG) == LEGACY_RECOVERY_CONFIG_SHA, "PREDECESSOR_CONFIG_CHANGED")
    return path, path.read_bytes()


def notification_predecessor(node):
    """Accept either a clean first install or the one verified deployed release."""
    release = TRADING / "notification-releases" / UPGRADE_FROM
    expected = service_files(release, node)
    present = [p.exists() or p.is_symlink() for p in expected]
    if not any(present):
        require(properties(RECOVERY + ".service", ("LoadState",))["LoadState"] == "not-found", "RECOVERY_UNIT_EXISTS")
        return {}
    require(all(present), "PARTIAL_NOTIFICATION_INSTALL")
    protected(release, directory=True)
    marker = release / ".disdex-release-sha"
    protected(marker)
    require(marker.read_text().strip() == UPGRADE_FROM, "PREDECESSOR_MARKER_CHANGED")
    consumer_release = release
    protected(OVERRIDE)
    consumer_config = OVERRIDE.read_bytes()
    if consumer_config != expected[OVERRIDE]:
        # The previous failed upgrade deliberately kept the compatible
        # consumer. Verify that exact installed consumer, not any newer one.
        consumer_release = release.parent / RETAINED_CONSUMER
        require(consumer_config == service_files(consumer_release, node)[OVERRIDE], "PREDECESSOR_CONFIG_CHANGED")
        protected(consumer_release, directory=True)
        consumer_marker = consumer_release / ".disdex-release-sha"
        protected(consumer_marker)
        require(consumer_marker.read_text().strip() == RETAINED_CONSUMER, "RETAINED_CONSUMER_MARKER_CHANGED")
        expected[OVERRIDE] = consumer_config
    for path, contents in expected.items():
        protected(path)
        require(path.read_bytes() == contents and stat.S_IMODE(path.lstat().st_mode) == 0o644, "PREDECESSOR_CONFIG_CHANGED")
    for suffix in (".service", ".timer"):
        unit = RECOVERY + suffix
        dropins = SYSTEMD / (unit + ".d")
        require(not dropins.is_symlink(), "RECOVERY_DROPINS")
        files = {f.name for f in dropins.glob("*.conf")}
        active_override = ""
        if suffix == ".service" and files == {LEGACY_RECOVERY_OVERRIDE_NAME}:
            path, contents = legacy_recovery_override(dropins)
            expected[path] = contents
            active_override = str(path)
        else:
            require(not files, "RECOVERY_DROPINS")
        state = properties(unit, ("LoadState", "FragmentPath", "DropInPaths", "NeedDaemonReload"))
        require(state["LoadState"] == "loaded" and state["FragmentPath"] == str(SYSTEMD / unit)
                and state["DropInPaths"] == active_override and state["NeedDaemonReload"] == "no", "PREDECESSOR_UNIT_CHANGED")
    for unit in (NOTIFIER + ".timer", RECOVERY + ".timer"):
        state = properties(unit, ("ActiveState", "UnitFileState"))
        require(state["ActiveState"] == "active" and state["UnitFileState"] == "enabled", "PREDECESSOR_TIMER_CHANGED")
    state = properties(NOTIFIER + ".service", ("WorkingDirectory", "DropInPaths", "NeedDaemonReload"))
    require(state["WorkingDirectory"] == str(consumer_release) and state["NeedDaemonReload"] == "no"
            and state["DropInPaths"].split()[-1:] == [str(OVERRIDE)], "PREDECESSOR_CONSUMER_CHANGED")
    return expected


def rollback(config_paths, collector_started, predecessor=None):
    predecessor = predecessor or {}
    # New terminal-partial records need the upgraded consumer even on collector failure.
    if predecessor:
        systemctl("stop", RECOVERY + ".timer")
        wait_inactive(RECOVERY + ".service")
        if not collector_started:
            systemctl("stop", NOTIFIER + ".timer")
            wait_inactive(NOTIFIER + ".service")
    elif collector_started:
        systemctl("disable", "--now", RECOVERY + ".timer")
        wait_inactive(RECOVERY + ".service")
    for path in config_paths:
        if not (collector_started and path == OVERRIDE):
            if path in predecessor:
                atomic_write(path, predecessor[path])
            else:
                path.unlink(missing_ok=True)
    systemctl("daemon-reload")
    systemctl("start", NOTIFIER + ".timer")
    if predecessor:
        systemctl("start", RECOVERY + ".timer")
        return "PREDECESSOR_RECOVERY_RESTORED_CONSUMER_RETAINED" if collector_started else "PREDECESSOR_RESTORED"
    return "COMPATIBLE_CONSUMER_RETAINED" if collector_started else "NOTIFICATION_CONFIG_RESTORED"


def apply_release(args, before, node, deps, fresh_at):
    stage = Path(args.stage)
    require(re.fullmatch(r"/var/lib/disdex/unified-deploy/trade-fill-notifications/[0-9]+", str(stage)), "STAGE_PATH")
    protected(stage, directory=True)
    archive_path = stage / "runtime.tgz"
    protected(archive_path)
    require(digest(archive_path) == args.archive_sha256, "ARCHIVE_HASH")
    release = TRADING / "notification-releases" / args.source_sha
    config_paths = service_files(release, node)
    require(not release.exists() and not release.is_symlink(), "RELEASE_EXISTS")
    predecessor = notification_predecessor(node)
    with tarfile.open(archive_path, "r:gz") as archive:
        members = validate_members(archive)
        release.parent.mkdir(mode=0o755, exist_ok=True)
        protected(release.parent, directory=True)
        release.mkdir(mode=0o755)
        for member in members:
            target = release / member.name
            if member.isdir():
                target.mkdir(mode=0o755, parents=True, exist_ok=True)
            else:
                target.parent.mkdir(mode=0o755, parents=True, exist_ok=True)
                with archive.extractfile(member) as source:
                    atomic_write(target, source.read(), 0o444)
    atomic_write(release / ".disdex-release-sha", (args.source_sha + "\n").encode(), 0o444)
    (release / "node_modules").symlink_to(deps, target_is_directory=True)
    config = json.loads((release / CONFIG).read_bytes())
    require(config.get("baselineAt") == BASELINE, "BASELINE_CHANGED")
    tsx = release / "node_modules/tsx/dist/cli.mjs"
    command(["/usr/sbin/runuser", "-u", "deploy", "--", str(node), str(tsx),
             str(release / "scripts/ops/root/disdex-trade-fill-recovery.ts"), "--config", str(release / CONFIG), "--once", "--inspect-only"], cwd=release)
    backup = stage / "notification-backup"
    backup.mkdir(mode=0o700)
    atomic_write(backup / "before.json", json.dumps(before).encode(), 0o600)
    for path, contents in predecessor.items():
        atomic_write(backup / ("notifier.conf" if path == OVERRIDE else path.name), contents, 0o600)
    written, collector_started, cutover_started = [], False, False
    try:
        require(time.monotonic() - fresh_at < 90 and snapshot(args.boot_plan_sha256) == before, "PREFLIGHT_STALE_OR_CHANGED")
        require(notification_predecessor(node) == predecessor, "PREDECESSOR_CHANGED")
        cutover_started = True
        if predecessor:
            systemctl("stop", RECOVERY + ".timer")
            wait_inactive(RECOVERY + ".service")
        systemctl("stop", NOTIFIER + ".timer")
        wait_inactive(NOTIFIER + ".service")
        require(time.monotonic() - fresh_at < 90 and snapshot(args.boot_plan_sha256) == before, "PREFLIGHT_STALE_OR_CHANGED")
        for name in ("state.json", "inbox.jsonl", "recovery-state.json"):
            p = QUEUE / name
            if name == "recovery-state.json" and not p.exists() and not p.is_symlink():
                continue
            require(p.is_file() and not p.is_symlink(), "QUEUE_PATH")
            shutil.copyfile(p, backup / name)
            (backup / name).chmod(0o600)
        for path, contents in config_paths.items():
            written.append(path)
            atomic_write(path, contents)
        override = SYSTEMD / (RECOVERY + ".service.d") / LEGACY_RECOVERY_OVERRIDE_NAME
        if override in predecessor:
            require(legacy_recovery_override(override.parent)[1] == predecessor[override], "PREDECESSOR_CHANGED")
            written.append(override)
            override.unlink()
        systemctl("daemon-reload")
        require(str(release) in properties(NOTIFIER + ".service", ("ExecStart",))["ExecStart"], "CONSUMER_WIRING")
        recovery = properties(RECOVERY + ".service", ("ExecStart", "DropInPaths"))
        require(str(release / CONFIG) in recovery["ExecStart"] and not recovery["DropInPaths"], "RECOVERY_WIRING")
        systemctl("start", NOTIFIER + ".service", timeout=65)
        require(properties(NOTIFIER + ".service", ("Result",))["Result"] == "success", "CONSUMER_FAILED")
        systemctl("start", NOTIFIER + ".timer")
        collector_started = True
        systemctl("start", RECOVERY + ".service", timeout=65)
        require(properties(RECOVERY + ".service", ("Result",))["Result"] == "success", "RECOVERY_FAILED")
        systemctl("start", NOTIFIER + ".service", timeout=65)
        require(properties(NOTIFIER + ".service", ("Result",))["Result"] == "success", "CONSUMER_FAILED")
        systemctl("enable", "--now", RECOVERY + ".timer")
        for unit in (NOTIFIER + ".timer", RECOVERY + ".timer"):
            require(properties(unit, ("ActiveState",))["ActiveState"] == "active", "TIMER_NOT_ACTIVE")
        require(snapshot(args.boot_plan_sha256) == before, "TRADING_BASELINE_CHANGED")
        atomic_write(stage / "applied.json", json.dumps({"sourceSha": args.source_sha, "baselineAt": BASELINE,
                     "previousNotificationSha": UPGRADE_FROM if predecessor else None,
                     "appliedAt": int(time.time() * 1000), "tradingUnchanged": True}).encode(), 0o600)
    except Exception:
        if cutover_started:
            result = rollback(written, collector_started, predecessor)
            print(json.dumps({"phase": "NOTIFICATION_ROLLBACK", "result": result}), flush=True)
        raise


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", required=True, choices=("preflight", "apply"))
    parser.add_argument("--source-sha", required=True)
    parser.add_argument("--boot-plan-sha256", required=True)
    parser.add_argument("--stage")
    parser.add_argument("--archive-sha256")
    args = parser.parse_args()
    require(os.geteuid() == 0 and re.fullmatch("[0-9a-f]{40}", args.source_sha), "ROOT_OR_SHA")
    require(re.fullmatch("[0-9a-f]{64}", args.boot_plan_sha256), "BOOT_PLAN_DIGEST_INVALID")
    before = snapshot(args.boot_plan_sha256)
    require(properties(NOTIFIER + ".timer", ("ActiveState",))["ActiveState"] == "active", "NOTIFIER_TIMER_OFF")
    for unit in ("disdex-trade-fill-email-dispatch.timer", "disdex-trade-fill-email-dispatch.service"):
        require(properties(unit, ("ActiveState",))["ActiveState"] not in ("active", "activating"), "SECOND_CONSUMER")
    node, deps = dependency_runtime()
    signed_preflight()
    fresh_at = time.monotonic()
    lock_path = OPS / "deployment-execution.lock"
    protected(lock_path)
    with lock_path.open("rb") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        require(time.monotonic() - fresh_at < 30 and snapshot(args.boot_plan_sha256) == before, "PREFLIGHT_RACE")
        if args.mode == "apply":
            require(args.stage and args.archive_sha256 and re.fullmatch("[0-9a-f]{64}", args.archive_sha256), "APPLY_ARGUMENTS")
            apply_release(args, before, node, deps, fresh_at)
        else:
            notification_predecessor(node)
    print(json.dumps({"phase": "NOTIFICATION_" + args.mode.upper() + "_PASS", "sourceSha": args.source_sha,
                      "bootPlanSha256": args.boot_plan_sha256,
                      "runnerPids": {unit: int(row["MainPID"]) for unit, row in before["units"].items()},
                      "ordersSent": 0, "cancelsSent": 0, "tradingChanges": 0}), flush=True)


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        reason = str(error) if re.fullmatch(r"NOTIFICATION_[A-Z_]+", str(error)) else "NOTIFICATION_INSTALL_FAILED"
        print(json.dumps({"phase": "FAIL_CLOSED", "reason": reason}), flush=True)
        raise SystemExit(1)

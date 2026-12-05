#!/usr/bin/env python3
"""Repair the release-pinned monitor supervisors without touching trading state.

This transaction is intentionally narrower than the runner cutover.  It only
binds the watchdog and health snapshot to the already-running candidate pins,
and records an expected ALERT exit (2) from the read-only audit service as a
successful *audit execution*.  It never changes runner pins, orders, stops,
the kill switch, or the shared-risk state.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
from typing import Any


RUNNER_KEYS = (
    "V12_V4",
    "PENGU_V8",
    "QUALITY102_CAUSAL_V1",
    "V52",
    "FET_BRK48_RESIDUAL",
    "IDLE_PRIORITY_SHORT",
    "HYPE_TREND_LONG",
)
SERVICE_PREFIXES = {
    "V12_V4": "disdex-v12-v4",
    "PENGU_V8": "disdex-pengu-dual-ls-v2",
    "QUALITY102_CAUSAL_V1": "disdex-quality102-causal-v1",
    "V52": "disdex-v52-aster-only",
    "FET_BRK48_RESIDUAL": "disdex-fet-brk48",
    "IDLE_PRIORITY_SHORT": "disdex-idle-priority-short",
    "HYPE_TREND_LONG": "disdex-hype-long",
}
REPO = "dunamishajime-bit/-ai-dex-manager"
DEPLOYMENT_TARGET = "professional-dismanager.net"
OPERATOR_TARGET = "DD1296_FINAL_ALLIN_10BPS"
PINS_PATH = Path("/etc/disdex/runner-pins.json")
PLAN_PATH = Path("/var/lib/disdex/unified-deploy/current-plan.json")
KILL_PATH = Path("/var/lib/disdex/shared/kill-switch.json")
HEALTH_ROOT = Path("/var/lib/disdex/runner-health")
RUNTIME_ROOT = Path("/etc/disdex/current-runtime")
SYSTEMD_ROOT = Path("/etc/systemd/system")
WATCHDOG_UNIT = "disdex-runner-watchdog.service"
HEALTH_UNIT = "disdex-runner-health-snapshot.service"
AUDIT_UNIT = "disdex-seven-runner-readonly-audit.service"
WATCHDOG_TIMER = "disdex-runner-watchdog.timer"
AUDIT_TIMER = "disdex-seven-runner-readonly-audit.timer"


class RepairError(RuntimeError):
    pass


def exact_sha(value: Any) -> bool:
    return bool(re.fullmatch(r"[0-9a-f]{40}", str(value or "")))


def release_root(sha: str) -> Path:
    if not exact_sha(sha):
        raise RepairError("TARGET_SHA_INVALID")
    return Path("/home/deploy/disdex-trading/releases") / sha


def run(*args: str, input_text: str | None = None, check: bool = True) -> str:
    proc = subprocess.run(
        list(args),
        input=input_text,
        text=True,
        capture_output=True,
        check=False,
        timeout=90,
    )
    if check and proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip()[-800:]
        raise RepairError(f"COMMAND_FAILED:{args[0]}:{detail}")
    return proc.stdout


def load_json(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:  # pragma: no cover - root diagnostics
        raise RepairError(f"JSON_UNREADABLE:{path}") from exc
    if not isinstance(value, dict):
        raise RepairError(f"JSON_NOT_OBJECT:{path}")
    return value


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def systemd_show(unit: str) -> dict[str, str]:
    raw = run(
        "/usr/bin/systemctl",
        "show",
        unit,
        "--no-pager",
        "-p",
        "Id",
        "-p",
        "LoadState",
        "-p",
        "ActiveState",
        "-p",
        "SubState",
        "-p",
        "Result",
        "-p",
        "MainPID",
        "-p",
        "NRestarts",
        "-p",
        "ExecMainStatus",
        "-p",
        "ExecStart",
        "-p",
        "WorkingDirectory",
        "-p",
        "EnvironmentFiles",
        "-p",
        "DropInPaths",
        "-p",
        "SuccessExitStatus",
    )
    result: dict[str, str] = {}
    for line in raw.splitlines():
        if "=" in line:
            key, value = line.split("=", 1)
            result[key] = value
    return result


def validate_monitor_only_plan(plan: dict[str, Any], target_sha: str | None = None) -> None:
    if target_sha is not None and plan.get("sourceSha") != target_sha:
        raise RepairError("PLAN_SOURCE_SHA_MISMATCH")
    if plan.get("ordersEnabled") is not False:
        raise RepairError("ORDERS_MUST_REMAIN_DISABLED")


def validate_contract(target_sha: str) -> tuple[dict[str, Any], dict[str, Any], str]:
    root = release_root(target_sha)
    marker = root / ".disdex-release-sha"
    if not root.is_dir() or not marker.is_file() or marker.read_text().strip() != target_sha:
        raise RepairError("TARGET_RELEASE_NOT_IMMUTABLE")
    for rel in (
        "scripts/ops/root/disdex-runner-watchdog-current.mjs",
        "scripts/ops/root/disdex-runner-health-snapshot-current.mjs",
    ):
        if not (root / rel).is_file():
            raise RepairError(f"TARGET_MONITOR_SCRIPT_MISSING:{rel}")

    pins = load_json(PINS_PATH)
    if pins.get("target") != DEPLOYMENT_TARGET or not isinstance(pins.get("runners"), dict):
        raise RepairError("RUNNER_PINS_TARGET_INVALID")
    for key in RUNNER_KEYS:
        item = pins["runners"].get(key)
        expected_unit = f"{SERVICE_PREFIXES[key]}@{target_sha}.service"
        if not isinstance(item, dict):
            raise RepairError(f"RUNNER_PIN_MISSING:{key}")
        if item.get("sha") != target_sha or item.get("releaseRoot") != str(root):
            raise RepairError(f"RUNNER_PIN_SHA_MISMATCH:{key}")
        if item.get("serviceUnit") != expected_unit or item.get("monitorOnly") is not True:
            raise RepairError(f"RUNNER_PIN_UNIT_OR_MODE_INVALID:{key}")

    plan = load_json(PLAN_PATH)
    if plan.get("sourceSha") != target_sha or plan.get("deploymentTarget") != DEPLOYMENT_TARGET:
        raise RepairError("CURRENT_PLAN_SOURCE_MISMATCH")
    if plan.get("runners", {}) and any(plan["runners"].get(key) != target_sha for key in RUNNER_KEYS):
        raise RepairError("CURRENT_PLAN_RUNNER_MISMATCH")
    validate_monitor_only_plan(plan, target_sha)

    kill = load_json(KILL_PATH)
    if not (
        kill.get("active") is True
        and kill.get("action") == "HOLD_PROTECTED"
        and kill.get("scope") == "GLOBAL"
    ):
        raise RepairError("GLOBAL_HOLD_NOT_PROTECTED")

    for safety_key in ("SHARED_CRYPTO_RISK", "MARGIN_GUARD"):
        item = pins["runners"].get(safety_key)
        if not isinstance(item, dict) or not exact_sha(item.get("sha")):
            raise RepairError(f"SAFETY_PIN_INVALID:{safety_key}")
        status = systemd_show(str(item.get("serviceUnit")))
        if status.get("ActiveState") != "active" or status.get("SubState") != "running":
            raise RepairError(f"SAFETY_SERVICE_NOT_RUNNING:{safety_key}")
    return pins, plan, sha256_file(KILL_PATH)


def _line(key: str, value: Any) -> str:
    rendered = str(value).replace("\\", "/") if isinstance(value, Path) else str(value)
    return f"{key}={rendered}"


def build_watchdog_env(target_sha: str, pins: dict[str, Any]) -> str:
    root = release_root(target_sha)
    rows = [
        _line("DISDEX_WATCHDOG_HEALTH_ROOT", HEALTH_ROOT),
        _line("DISDEX_WATCHDOG_RELEASE_ROOT", root),
        _line("DISDEX_WATCHDOG_EXPECTED_SHA", target_sha),
        _line("DISDEX_WATCHDOG_APPROVED_SHA", target_sha),
        _line("DISDEX_WATCHDOG_RUNNER_SHA", target_sha),
        _line("DISDEX_WATCHDOG_RUNNER_ROOT", root),
        _line("DISDEX_WATCHDOG_V12_EXPECTED_SHA", target_sha),
        _line("DISDEX_WATCHDOG_V12_RELEASE_ROOT", root),
        _line("DISDEX_WATCHDOG_MODE", "MONITOR_ONLY"),
        _line("DISDEX_WATCHDOG_V12_MODE", "V4"),
        _line("DISDEX_WATCHDOG_V12_DISABLED_REASON", "STABLE4_DD30_MONITOR_ONLY"),
        _line("DISDEX_WATCHDOG_V12_OPERATOR_ACTIVATION_PATH", "/var/lib/disdex/shared/operator-activation/v12-v4-full.json"),
        _line("DISDEX_WATCHDOG_OPERATOR_ACTIVATION_PATH", "/var/lib/disdex/shared/operator-activation/current.json"),
    ]
    env_names = {
        "PENGU_V8": "PENGU",
        "V52": "V52",
        "QUALITY102_CAUSAL_V1": "Q102",
        "FET_BRK48_RESIDUAL": "FET",
        "HYPE_TREND_LONG": "HYPE",
        "IDLE_PRIORITY_SHORT": "IDLE",
    }
    for key, suffix in env_names.items():
        rows.extend(
            [
                _line(f"DISDEX_WATCHDOG_{suffix}_EXPECTED_SHA", target_sha),
                _line(f"DISDEX_WATCHDOG_{suffix}_RELEASE_ROOT", root),
            ]
        )
    service_keys = {"V12_V4": "V12", **env_names}
    for key, suffix in service_keys.items():
        rows.append(_line(f"DISDEX_WATCHDOG_{suffix}_SERVICE_UNIT", pins["runners"][key]["serviceUnit"]))
    rows.extend(
        [
            _line("DISDEX_WATCHDOG_SHARED_RISK_EXPECTED_SHA", pins["runners"]["SHARED_CRYPTO_RISK"]["sha"]),
            _line("DISDEX_WATCHDOG_MARGIN_GUARD_EXPECTED_SHA", pins["runners"]["MARGIN_GUARD"]["sha"]),
            _line("DISDEX_WATCHDOG_STATE_PATH", HEALTH_ROOT / "private" / "watchdog-current-state.json"),
            _line("DISDEX_WATCHDOG_AUDIT_PATH", HEALTH_ROOT / "private" / "watchdog-current-audit.json"),
            _line("DISDEX_WATCHDOG_LOCK_PATH", HEALTH_ROOT / "private" / "watchdog-current.lock"),
        ]
    )
    return "\n".join(rows) + "\n"


def build_health_env(target_sha: str, pins: dict[str, Any]) -> str:
    root = release_root(target_sha)
    rows = [
        _line("DISDEX_HEALTH_SNAPSHOT_HEALTH_ROOT", HEALTH_ROOT),
        _line("DISDEX_HEALTH_SNAPSHOT_EXPECTED_SHA", target_sha),
        _line("DISDEX_HEALTH_SNAPSHOT_RELEASE_ROOT", root),
        _line("DISDEX_HEALTH_SNAPSHOT_MODE", "MONITOR_ONLY"),
        _line("DISDEX_HEALTH_SNAPSHOT_MONITOR_ROOT", Path("/var/lib/disdex/stable4-dd30-monitor") / target_sha),
        _line("DISDEX_HEALTH_SNAPSHOT_V12_MODE", "V4"),
        _line("DISDEX_HEALTH_SNAPSHOT_V12_DISABLED_REASON", "STABLE4_DD30_MONITOR_ONLY"),
        _line("DISDEX_HEALTH_SNAPSHOT_V12_EXPECTED_SHA", target_sha),
        _line("DISDEX_HEALTH_SNAPSHOT_V12_RELEASE_ROOT", root),
    ]
    for key, suffix in {
        "PENGU_V8": "PENGU",
        "QUALITY102_CAUSAL_V1": "Q102",
        "V52": "V52",
        "FET_BRK48_RESIDUAL": "FET",
        "HYPE_TREND_LONG": "HYPE",
        "IDLE_PRIORITY_SHORT": "IDLE",
    }.items():
        rows.extend(
            [
                _line(f"DISDEX_HEALTH_SNAPSHOT_{suffix}_EXPECTED_SHA", target_sha),
                _line(f"DISDEX_HEALTH_SNAPSHOT_{suffix}_RELEASE_ROOT", root),
            ]
        )
    state_paths = {
        "V12": "/var/lib/disdex/v12-v4/heartbeat.json",
        "PENGU": "/var/lib/disdex/pengu-dual-ls-v2/runner-live.json",
        "Q102": "/var/lib/disdex/quality102-causal-v1/state.json",
        "V52": "/var/lib/disdex/v52-aster-only/runner-live.json",
        "FET": "/var/lib/disdex/fet-brk48-residual/state.json",
        "HYPE": "/var/lib/disdex/hype-zec-long/runner.json",
        "IDLE": "/var/lib/disdex/idle-priority/state.json",
    }
    for suffix, path in state_paths.items():
        rows.append(_line(f"DISDEX_HEALTH_SNAPSHOT_{suffix}_STATE_PATH", path))
    monitor_paths = {
        "V12": "/var/lib/disdex/runner-health/ticks/v12-v4.json",
        "PENGU": f"/var/lib/disdex/stable4-dd30-monitor/{target_sha}/pengu/monitor-tick.json",
        "Q102": "/var/lib/disdex/runner-health/ticks/quality102-causal-v1.json",
        "V52": "/var/lib/disdex/runner-health/ticks/v52-monitor.json",
        "FET": f"/var/lib/disdex/stable4-dd30-monitor/{target_sha}/fet/shadow.json",
        "HYPE": f"/var/lib/disdex/stable4-dd30-monitor/{target_sha}/hype/runner.json",
        # The IDLE runner publishes its authoritative completed-tick evidence
        # under runner-health/ticks. Its shadow state.json is diagnostic state
        # and can remain stale while the runner is still ticking.
        "IDLE": "/var/lib/disdex/runner-health/ticks/idle-priority-short.json",
    }
    for suffix, path in monitor_paths.items():
        rows.append(_line(f"DISDEX_HEALTH_SNAPSHOT_{suffix}_MONITOR_TICK_PATH", path))
    shared = pins["runners"]["SHARED_CRYPTO_RISK"]
    margin = pins["runners"]["MARGIN_GUARD"]
    rows.extend(
        [
            _line("DISDEX_HEALTH_SNAPSHOT_SHARED_RISK_STATE_PATH", "/var/lib/disdex/shared/crypto-daily-risk.json"),
            _line("DISDEX_HEALTH_SNAPSHOT_SHARED_RISK_SERVICE_UNIT", shared["serviceUnit"]),
            _line("DISDEX_HEALTH_SNAPSHOT_SHARED_RISK_RELEASE_ROOT", shared["releaseRoot"]),
            _line("DISDEX_HEALTH_SNAPSHOT_MARGIN_STATE_PATH", "/var/lib/disdex/shared/margin-risk/guard-live.json"),
            _line("DISDEX_HEALTH_SNAPSHOT_MARGIN_SERVICE_UNIT", margin["serviceUnit"]),
            _line("DISDEX_HEALTH_SNAPSHOT_MARGIN_RELEASE_ROOT", margin["releaseRoot"]),
            _line("DISDEX_HEALTH_SNAPSHOT_DEPLOYMENT_TARGET", DEPLOYMENT_TARGET),
            _line("DISDEX_HEALTH_SNAPSHOT_OPERATOR_TARGET", OPERATOR_TARGET),
            _line("DISDEX_HEALTH_SNAPSHOT_CANONICAL_PATH", HEALTH_ROOT / "current.json"),
        ]
    )
    return "\n".join(rows) + "\n"


def build_watchdog_dropin(target_sha: str) -> str:
    root = release_root(target_sha)
    env = RUNTIME_ROOT / f"{target_sha}.watchdog.env"
    script = root / "scripts/ops/root/disdex-runner-watchdog-current.mjs"
    root_text = str(root).replace("\\", "/")
    env_text = str(env).replace("\\", "/")
    script_text = str(script).replace("\\", "/")
    health_text = str(HEALTH_ROOT).replace("\\", "/")
    return "\n".join(
        [
            "# Root-managed monitor-only supervisor pin; no order or position authority.",
            "[Service]",
            "EnvironmentFile=",
            f"EnvironmentFile={env_text}",
            f"WorkingDirectory={root_text}",
            "ExecStartPre=",
            f"ExecStartPre=/usr/bin/test -f {root_text}/.disdex-release-sha",
            f"ExecStartPre=/usr/bin/grep -Fxq {target_sha} {root_text}/.disdex-release-sha",
            "ExecStart=",
            f"ExecStart=/usr/bin/node {script_text}",
            f"ReadWritePaths={health_text}",
            "",
        ]
    )


def build_health_dropin(target_sha: str) -> str:
    root = release_root(target_sha)
    env = RUNTIME_ROOT / f"{target_sha}.health-snapshot.env"
    script = root / "scripts/ops/root/disdex-runner-health-snapshot-current.mjs"
    root_text = str(root).replace("\\", "/")
    env_text = str(env).replace("\\", "/")
    script_text = str(script).replace("\\", "/")
    health_text = str(HEALTH_ROOT).replace("\\", "/")
    return "\n".join(
        [
            "# Root-managed monitor-only health snapshot pin; no order or position authority.",
            "[Service]",
            "EnvironmentFile=",
            f"EnvironmentFile={env_text}",
            f"WorkingDirectory={root_text}",
            "ExecStartPre=",
            f"ExecStartPre=/usr/bin/test -f {root_text}/.disdex-release-sha",
            f"ExecStartPre=/usr/bin/grep -Fxq {target_sha} {root_text}/.disdex-release-sha",
            "ExecStart=",
            f"ExecStart=/usr/bin/node {script_text}",
            f"ReadWritePaths={health_text}/heartbeats",
            "",
        ]
    )


def build_audit_dropin() -> str:
    return "\n".join(
        [
            "# Audit exit 2 means the read-only audit executed and reported ALERT; the JSON/journal remains authoritative.",
            "# ALERT remains in journal; only systemd execution status is normalized.",
            "[Service]",
            "SuccessExitStatus=2",
            "",
        ]
    )


def atomic_write(path: Path, content: str, mode: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False) as handle:
        handle.write(content)
        handle.flush()
        os.fsync(handle.fileno())
        tmp = Path(handle.name)
    os.chmod(tmp, mode)
    os.chown(tmp, 0, 0)
    os.replace(tmp, path)


def backup_paths(paths: list[Path]) -> tuple[Path, dict[Path, bool]]:
    backup_root = Path("/root/disdex-recovery-20261129") / f"monitor-supervisor-{int(time.time())}"
    backup_root.mkdir(parents=True, mode=0o700, exist_ok=False)
    existed: dict[Path, bool] = {}
    for path in paths:
        existed[path] = path.exists()
        if path.exists():
            destination = backup_root / path.as_posix().lstrip("/").replace("/", "__")
            shutil.copy2(path, destination)
    return backup_root, existed


def restore_paths(paths: list[Path], backup_root: Path, existed: dict[Path, bool]) -> None:
    for path in paths:
        backup = backup_root / path.as_posix().lstrip("/").replace("/", "__")
        if existed.get(path) and backup.is_file():
            shutil.copy2(backup, path)
        elif not existed.get(path) and path.exists():
            path.unlink()


def service_effects(units: list[str]) -> dict[str, int]:
    return {unit: int(systemd_show(unit).get("NRestarts", "0") or 0) for unit in units}


def require_timer(timer: str) -> None:
    props = systemd_show(timer)
    if props.get("ActiveState") != "active" or props.get("SubState") != "waiting":
        raise RepairError(f"TIMER_NOT_WAITING:{timer}")


def verify_effective(target_sha: str) -> dict[str, Any]:
    root = release_root(target_sha)
    watchdog = systemd_show(WATCHDOG_UNIT)
    health = systemd_show(HEALTH_UNIT)
    audit = systemd_show(AUDIT_UNIT)
    if str(root) not in watchdog.get("WorkingDirectory", "") or str(root) not in watchdog.get("ExecStart", ""):
        raise RepairError("WATCHDOG_EFFECTIVE_PIN_MISMATCH")
    if str(root) not in health.get("WorkingDirectory", "") or str(root) not in health.get("ExecStart", ""):
        raise RepairError("HEALTH_EFFECTIVE_PIN_MISMATCH")
    if "2" not in audit.get("SuccessExitStatus", "").split():
        raise RepairError("AUDIT_ALERT_EXIT_NOT_NORMALIZED")
    require_timer(WATCHDOG_TIMER)
    require_timer(AUDIT_TIMER)
    if audit.get("Result") not in ("success", ""):
        raise RepairError("AUDIT_SERVICE_EXECUTION_FAILED")
    return {
        "watchdog": {k: watchdog.get(k) for k in ("ActiveState", "SubState", "Result", "ExecMainStatus", "NRestarts")},
        "healthSnapshot": {k: health.get(k) for k in ("ActiveState", "SubState", "Result", "ExecMainStatus", "NRestarts")},
        "audit": {k: audit.get(k) for k in ("ActiveState", "SubState", "Result", "ExecMainStatus", "NRestarts", "SuccessExitStatus")},
    }


def verify_owner_token(args: argparse.Namespace, target_sha: str) -> None:
    token = sys.stdin.read().strip()
    if not token:
        raise RepairError("OWNER_TOKEN_MISSING")
    helper = release_root(target_sha) / "scripts/ops/deploy/disdex_owner_approval.py"
    if not helper.is_file():
        raise RepairError("OWNER_APPROVAL_HELPER_MISSING")
    run(
        "/usr/bin/python3",
        str(helper),
        "verify",
        "--public-key",
        args.public_key,
        "--repository",
        REPO,
        "--sha",
        target_sha,
        "--scope",
        "FULL_PROJECT",
        "--operator",
        "dunamishajime-bit",
        "--plan-sha256",
        args.execution_plan_sha256,
        "--deployment-target",
        DEPLOYMENT_TARGET,
        "--operator-target",
        OPERATOR_TARGET,
        "--route",
        "GITHUB_ACTIONS",
        "--orders-enabled",
        "false",
        input_text=token,
    )


def apply(args: argparse.Namespace) -> dict[str, Any]:
    target = args.target_sha
    pins, plan, hold_digest_before = validate_contract(target)
    if args.plan:
        execution_plan = load_json(Path(args.plan))
        repair_plan_sha256 = args.repair_plan_sha256 or args.execution_plan_sha256
        if sha256_file(Path(args.plan)) != repair_plan_sha256:
            raise RepairError("EXECUTION_PLAN_SHA256_MISMATCH")
        if execution_plan.get("targetSha") not in (target, "GITHUB_RUN_HEAD_SHA") or execution_plan.get("ordersEnabled") is not False:
            raise RepairError("EXECUTION_PLAN_NOT_MONITOR_ONLY")
    verify_owner_token(args, target)
    runner_pins = pins["runners"]
    runner_units = [runner_pins[key]["serviceUnit"] for key in RUNNER_KEYS]
    restart_before = service_effects(runner_units)
    paths = [
        RUNTIME_ROOT / f"{target}.watchdog.env",
        RUNTIME_ROOT / f"{target}.health-snapshot.env",
        SYSTEMD_ROOT / "disdex-runner-watchdog.service.d" / f"~~~~disdex-monitor-supervisor-{target[:12]}.conf",
        SYSTEMD_ROOT / "disdex-runner-health-snapshot.service.d" / f"~~~~disdex-monitor-supervisor-{target[:12]}.conf",
        SYSTEMD_ROOT / "disdex-seven-runner-readonly-audit.service.d" / "~~~~disdex-monitor-audit-status.conf",
    ]
    backup_root, existed = backup_paths(paths)
    try:
        atomic_write(paths[0], build_watchdog_env(target, pins), 0o600)
        atomic_write(paths[1], build_health_env(target, pins), 0o600)
        atomic_write(paths[2], build_watchdog_dropin(target), 0o644)
        atomic_write(paths[3], build_health_dropin(target), 0o644)
        atomic_write(paths[4], build_audit_dropin(), 0o644)
        run("/usr/bin/systemctl", "daemon-reload")
        run("/usr/bin/systemctl", "start", HEALTH_UNIT)
        health = systemd_show(HEALTH_UNIT)
        if health.get("Result") != "success" or health.get("ExecMainStatus") not in ("0", ""):
            raise RepairError("HEALTH_SNAPSHOT_EXECUTION_FAILED")
        run("/usr/bin/systemctl", "start", WATCHDOG_UNIT)
        watchdog = systemd_show(WATCHDOG_UNIT)
        if watchdog.get("Result") != "success" or watchdog.get("ExecMainStatus") not in ("0", ""):
            raise RepairError("WATCHDOG_EXECUTION_FAILED")
        run("/usr/bin/systemctl", "start", AUDIT_UNIT)
        effective = verify_effective(target)
        restart_after = service_effects(runner_units)
        if any(restart_after[u] != restart_before[u] for u in runner_units):
            raise RepairError("RUNNER_RESTART_COUNT_CHANGED")
        if sha256_file(KILL_PATH) != hold_digest_before:
            raise RepairError("GLOBAL_HOLD_CHANGED")
        print(
            json.dumps(
                {
                    "status": "DISDEX_MONITOR_SUPERVISOR_REPAIR_PASS",
                    "targetSha": target,
                    "backup": str(backup_root),
                    "ordersEnabled": False,
                    "globalHoldDigest": hold_digest_before,
                    "runnerRestartsUnchanged": True,
                    "watchdog": effective["watchdog"],
                    "healthSnapshot": effective["healthSnapshot"],
                    "audit": effective["audit"],
                    "tradingEffects": {"ordersSent": 0, "cancelsSent": 0, "positionChangesSent": 0},
                },
                sort_keys=True,
            )
        )
        return effective
    except Exception:
        restore_paths(paths, backup_root, existed)
        run("/usr/bin/systemctl", "daemon-reload", check=False)
        raise


def self_test() -> None:
    target = "b4d614f9a74b933308e72318df3b6b3aadde5d26"
    fake = {
        key: {
            "sha": target,
            "releaseRoot": str(release_root(target)),
            "serviceUnit": f"{SERVICE_PREFIXES[key]}@{target}.service",
            "monitorOnly": True,
        }
        for key in RUNNER_KEYS
    }
    fake["SHARED_CRYPTO_RISK"] = {"sha": "2" * 40, "releaseRoot": "/home/deploy/disdex-trading/releases/" + "2" * 40, "serviceUnit": "disdex-shared-crypto-risk@" + "2" * 40 + ".service"}
    fake["MARGIN_GUARD"] = {"sha": "3" * 40, "releaseRoot": "/home/deploy/disdex-trading/releases/" + "3" * 40, "serviceUnit": "disdex-v12-v52-margin-guard@" + "3" * 40 + ".service"}
    watchdog = build_watchdog_env(target, {"runners": fake})
    health = build_health_env(target, {"runners": fake})
    assert f"DISDEX_WATCHDOG_Q102_EXPECTED_SHA={target}" in watchdog
    assert "DISDEX_WATCHDOG_SHARED_RISK_EXPECTED_SHA=" + "2" * 40 in watchdog
    assert f"DISDEX_HEALTH_SNAPSHOT_HYPE_EXPECTED_SHA={target}" in health
    assert "EnvironmentFile=\nEnvironmentFile=" in build_watchdog_dropin(target)
    assert "SuccessExitStatus=2" in build_audit_dropin()
    try:
        validate_monitor_only_plan({"sourceSha": target, "ordersEnabled": True}, target)
    except RepairError:
        pass
    else:
        raise AssertionError("orders-enabled plan was accepted")
    print("DISDEX_MONITOR_SUPERVISOR_SELFTEST_PASS")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--target-sha", required=False)
    parser.add_argument("--plan")
    parser.add_argument("--execution-plan-sha256")
    parser.add_argument("--repair-plan-sha256")
    parser.add_argument("--public-key")
    parser.add_argument("--self-test", action="store_true")
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    if args.self_test:
        self_test()
        return
    if args.verify:
        if not args.target_sha:
            raise SystemExit("target is required")
        validate_contract(args.target_sha)
        print(json.dumps({"status": "DISDEX_MONITOR_SUPERVISOR_VERIFY_PASS", "targetSha": args.target_sha, **verify_effective(args.target_sha)}, sort_keys=True))
        return
    if not args.target_sha or not args.plan or not args.execution_plan_sha256 or not args.public_key:
        raise SystemExit("target, plan, plan hash, and public key are required")
    apply(args)


if __name__ == "__main__":
    try:
        main()
    except RepairError as exc:
        print(json.dumps({"status": "DISDEX_MONITOR_SUPERVISOR_REPAIR_FAIL_CLOSED", "reason": str(exc), "tradingEffects": {"ordersSent": 0, "cancelsSent": 0, "positionChangesSent": 0}}))
        raise SystemExit(1)


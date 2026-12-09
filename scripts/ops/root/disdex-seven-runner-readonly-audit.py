#!/usr/bin/env python3
"""DisDex read-only audit: seven live runners, margin dependency and V52 forward gate.

Reads only local state and systemd. Does NOT call exchanges, place/cancel orders,
change Gross, activate runners, or alter protective positions. Writes one audit JSON.
"""
import argparse
import datetime as dt
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile
import time
from urllib.request import urlopen
from zoneinfo import ZoneInfo

BASE = Path("/var/lib/disdex")
OBSERVATION = BASE / "runner-health/private/mixed-runtime-observation.json"
RUNNERS = {
    "V12_V4": "V12_V4",
    "PENGU": "PENGU_V8",
    "Q102": "QUALITY102_CAUSAL_V1",
    "V52": "V52",
    "FET": "FET_BRK48_RESIDUAL",
    "HYPE": "HYPE_TREND_LONG",
    "IDLE": "IDLE_PRIORITY_SHORT",
}
SHA = re.compile(r"^[a-f0-9]{40}$")
GUARD = re.compile(r"^disdex-v12-v52-margin-guard@([a-f0-9]{40})\.service$")
FRESH_MS = 180_000

def get_json(p):
    return json.loads(Path(p).read_text(encoding="utf-8"))

def age(ts, now):
    try:
        delta = int(now - float(ts))
        return delta if delta >= 0 else 10**15
    except (ValueError, TypeError):
        return 10**15

def systemd(name):
    if not re.fullmatch(r"[A-Za-z0-9_.@-]+", name):
        raise ValueError("invalid-unit")
    fields = ("ActiveState", "MainPID", "NRestarts", "WorkingDirectory", "Requires", "After")
    p = subprocess.run(["systemctl", "show", name,
             *["--property=" + v for v in fields], "--no-pager"],
             capture_output=True, text=True, timeout=8, check=False)
    if p.returncode:
        raise ValueError("systemd-show-failed")
    return dict(line.split("=", 1) for line in p.stdout.splitlines() if "=" in line)

def marker_ok(sha, workdir):
    return (bool(SHA.fullmatch(str(sha)))
            and workdir == "/home/deploy/disdex-trading/releases/" + sha
            and (Path(workdir) / ".disdex-release-sha").read_text().strip() == sha)

def margin_guard_unit(requires, after):
    req = set(requires.split())
    aft = set(after.split())
    matches = sorted(x for x in req if GUARD.fullmatch(x))
    if len(matches) != 1 or matches[0] not in aft:
        raise ValueError("guard-requires-after-mismatch")
    return matches[0]

def v52_event():
    p = BASE / "v52-aster-only/audit-live.jsonl"
    try:
        raw = subprocess.run(["tail", "-n", "12", str(p)], capture_output=True,
                             text=True, timeout=8, check=False).stdout.splitlines()
        for line in reversed(raw):
            e = json.loads(line)
            if isinstance(e, dict):
                return {k: e[k] for k in ("event", "timestamp", "referenceFetch",
                        "newOrdersAllowed", "reason") if isinstance(e.get(k), (str, bool))}
    except (ValueError, json.JSONDecodeError, OSError, subprocess.TimeoutExpired):
        pass
    return {}

def quote_health_issues(data):
    if data.get("marketOpen") is not True:
        return []
    faults = []
    if data.get("status") != "ok" or data.get("connected") is not True or data.get("freshnessReady") is not True:
        faults.append("STOCK_REFERENCE_NOT_READY")
    rows = data.get("symbols") or {}
    threshold = data.get("maximumQuoteAgeMs", 30_000)
    for symbol in ("AMZN", "META", "MSFT", "NVDA", "TSLA"):
        quote = rows.get(symbol)
        if not isinstance(quote, dict) or not isinstance(quote.get("ageMs"), (int, float)) or quote["ageMs"] > threshold:
            faults.append("STOCK_REFERENCE_STALE_OR_MISSING:" + symbol)
    return faults

def read_current_observation(now):
    meta = OBSERVATION.lstat()
    if not stat.S_ISREG(meta.st_mode) or meta.st_uid != 0 or meta.st_mode & 0o077:
        raise ValueError("OBSERVATION_FILE_UNTRUSTED")
    value = get_json(OBSERVATION)
    if (value.get("schema") != "disdex-mixed-runner-observation/v1" or value.get("readOnly") is not True
            or age(value.get("observedAt"), now) > FRESH_MS or not isinstance(value.get("runners"), dict)):
        raise ValueError("OBSERVATION_MISSING_OR_STALE")
    return value


def audit(now=None):
    now = int(now if now is not None else time.time() * 1000)
    issues = []
    out = {"schema": "disdex-readonly-seven-runner-audit/v1", "asOf": now,
           "runners": {}, "marginDependency": {}, "v52Market": {}, "issues": issues,
           "preorderRestrictions": {}, "readOnly": True}
    try:
        observation = read_current_observation(now)
    except (OSError, ValueError, TypeError):
        observation = {"runners": {}}
        issues.append("CURRENT_PINNED_OBSERVATION_UNAVAILABLE")
    v52 = None
    for name, scope in RUNNERS.items():
        try:
            row = observation["runners"][scope]
            sha, unit = row["sourceSha"], row["serviceUnit"]
            info = systemd(unit)
            pid = int(info.get("MainPID") or 0)
            active = info.get("ActiveState") == "active" and pid > 0
            verified = (active and pid == row.get("mainPid") and marker_ok(sha, info.get("WorkingDirectory", ""))
                        and row.get("processStatus") == "CURRENT")
            decision = row.get("status")
            margin = row.get("preorderMargin") or {"status": "GUARD_EVIDENCE_UNAVAILABLE"}
            if margin.get("status") != "CURRENT":
                out["preorderRestrictions"][name] = margin.get("status")
            out["runners"][name] = {
                "sha": sha, "unit": unit, "pid": str(pid), "restarts": info.get("NRestarts"),
                "processStatus": "CURRENT" if verified else ("IDENTITY_MISMATCH" if active else "NOT_RUNNING"),
                "heartbeatAgeMs": age(row.get("tickCompletedAt"), now),
                "decisionStatus": decision,
                "runnerReportsNewOrdersAllowed": row.get("runnerReportsNewOrdersAllowed"),
                "ok": verified and decision == "CURRENT",
            }
            if not out["runners"][name]["ok"]:
                issues.append(name + ":" + (str(decision) if verified else out["runners"][name]["processStatus"]))
            if name == "V52" and verified:
                v52 = info
        except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
            out["runners"][name] = {"ok": False, "processStatus": "EVIDENCE_UNAVAILABLE"}
            issues.append(name + ":READ_ERROR:" + type(error).__name__)
    try:
        if not v52:
            raise ValueError("v52-unavailable")
        unit_name = margin_guard_unit(v52.get("Requires", ""), v52.get("After", ""))
        shared_sha = GUARD.fullmatch(unit_name).group(1)
        guard = systemd(unit_name)
        if guard.get("ActiveState") != "active" or int(guard.get("MainPID") or 0) < 1:
            raise ValueError("guard-not-running")
        if not marker_ok(shared_sha, guard.get("WorkingDirectory", "")):
            raise ValueError("guard-release-pin-broken")
        state = get_json(BASE / "shared/margin-risk/guard-live.json")
        if state.get("stage") != "HEALTHY" or state.get("ordersAllowed") is not True:
            raise ValueError("guard-not-healthy")
        max_age = max(360_000, int(state.get("pollIntervalMs") or 300_000) * 2 + 90_000)
        if age(state.get("checkedAt"), now) > max_age:
            raise ValueError("guard-state-stale")
        out["marginDependency"] = {"ok": True, "unit": unit_name,
               "sha": shared_sha, "pid": guard["MainPID"],
               "status": "HEALTHY", "ageMs": age(state["checkedAt"], now)}
    except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError, subprocess.TimeoutExpired) as e:
        issues.append("MARGIN_DEPENDENCY:" + str(e)[:100])
        out["marginDependency"] = {"ok": False}
    for service in ("disdex-stock-reference-free.service", "ai-dex-manager-ui.service"):
        try:
            val = systemd(service)
            if val.get("ActiveState") != "active" or int(val.get("MainPID") or 0) < 1:
                issues.append("SUPPORT_SERVICE_DOWN:" + service)
        except (ValueError, TypeError, subprocess.TimeoutExpired):
            issues.append("SUPPORT_SERVICE_UNVERIFIED:" + service)
    # Guard against duplicate old/new versions running at once.
    try:
        run = subprocess.run(["systemctl", "list-units", "--type=service",
                     "--state=running", "--no-legend", "--plain"], capture_output=True,
                     text=True, timeout=8, check=True)
        active = [line.split()[0] for line in run.stdout.splitlines() if line.strip()]
        prefixes = {"V12_V4":"disdex-v12-v4@", "PENGU":"disdex-pengu-dual-ls-v2@",
                    "Q102":"disdex-quality102-causal-v1@", "V52":"disdex-v52-aster-only@",
                    "FET":"disdex-fet-brk48@", "HYPE":"disdex-hype-long@",
                    "IDLE":"disdex-idle-priority-short@"}
        for label, prefix in prefixes.items():
            units = [unit for unit in active if unit.startswith(prefix)]
            expected = out["runners"].get(label, {}).get("unit")
            if len(units) != 1 or units[0] != expected:
                issues.append("DUPLICATE_OR_MISSING_LIVE_UNIT:" + label)
    except (OSError, ValueError, subprocess.TimeoutExpired, subprocess.CalledProcessError):
        issues.append("ACTIVE_UNIT_INVENTORY_UNAVAILABLE")
    try:
        # /health reads the localhost quote cache; no provider API call or order.
        with urlopen("http://127.0.0.1:8797/health", timeout=4) as reply:
            quote_state = json.loads(reply.read(100_000))
        if not isinstance(quote_state, dict):
            raise ValueError("bad-reference-health")
        issues.extend(quote_health_issues(quote_state))
        rows = quote_state.get("symbols") or {}
        out["stockReference"] = {
            "connected": quote_state.get("connected"),
            "marketOpen": quote_state.get("marketOpen"),
            "freshnessReady": quote_state.get("freshnessReady"),
            "healthReason": quote_state.get("healthReason"),
            "quoteAgeMs": {k: v.get("ageMs") for k, v in rows.items()
                            if k in ("AMZN", "META", "MSFT", "NVDA", "TSLA")
                            and isinstance(v, dict)},
        }
    except (OSError, ValueError, TypeError, json.JSONDecodeError) as e:
        issues.append("STOCK_REFERENCE_CACHE_UNAVAILABLE:" + type(e).__name__)
        out["stockReference"] = {"freshnessReady": False}
    try:
        risk = get_json(BASE / "shared/crypto-daily-risk.json")
        kill = get_json(BASE / "shared/kill-switch.json")
        out["globalHold"] = {"active": kill.get("active"), "scope": kill.get("scope"), "action": kill.get("action")}
        if kill.get("active") is not False and not (
            kill.get("active") is True and kill.get("scope") == "GLOBAL" and kill.get("action") == "HOLD_PROTECTED"
        ):
            issues.append("SHARED_KILL_ACTIVE_OR_UNKNOWN")
        if risk.get("sourceComplete") is not True or risk.get("tripped") is not False:
            issues.append("SHARED_RISK_BLOCKED_OR_INCOMPLETE")
        if age(risk.get("updatedAt"), now) > FRESH_MS:
            issues.append("SHARED_RISK_STALE")
    except (OSError, ValueError, json.JSONDecodeError):
        issues.append("SHARED_RISK_READ_ERROR")
    try:
        r = get_json(BASE / "v52-aster-only/runner-live.json")
        if r.get("runtimeCommitSha") != out.get("runners", {}).get("V52", {}).get("sha"):
            issues.append("V52_LEDGER_SHA_MISMATCH")
        if r.get("status") != "ready" or r.get("mode") != "LIVE":
            issues.append("V52_NOT_READY")
        ny = dt.datetime.fromtimestamp(now / 1000, tz=ZoneInfo("America/New_York"))
        market_open = ny.weekday() < 5 and (9, 30) <= (ny.hour, ny.minute) < (16, 0)
        if market_open and age(r.get("updatedAt"), now) > FRESH_MS:
            issues.append("V52_LEDGER_STALE")
        out["v52Market"] = {"nyDate": ny.date().isoformat(), "nyTime": ny.strftime("%H:%M:%S"),
            "nyWeekdaySessionByClock": market_open,
            "v52Status": r.get("status"), "latestEvent": v52_event(),
            "liveOrderLifecycleCertified": False}
    except (OSError, ValueError, json.JSONDecodeError):
        issues.append("V52_LEDGER_READ_ERROR")
    out["status"] = "PASS" if not issues else "ALERT"
    return out

def selftest():
    assert age(1001, 1000) > FRESH_MS
    assert age(None, 1000) > FRESH_MS
    assert age(999, 1000) == 1
    guard_name = "disdex-v12-v52-margin-guard@" + "b"*40 + ".service"
    assert GUARD.fullmatch(guard_name)
    assert margin_guard_unit(guard_name, guard_name) == guard_name
    try:
        margin_guard_unit(guard_name, "")
        assert False
    except ValueError:
        pass
    good = {"status":"ok","connected":True,"freshnessReady":True,"marketOpen":True,
            "maximumQuoteAgeMs":30000,"symbols":{s:{"ageMs":100} for s in ("AMZN","META","MSFT","NVDA","TSLA")}}
    assert quote_health_issues(good) == []
    assert "STOCK_REFERENCE_NOT_READY" in quote_health_issues(dict(good, freshnessReady=False))
    assert "STOCK_REFERENCE_STALE_OR_MISSING:NVDA" in quote_health_issues(
           dict(good, symbols=dict(good["symbols"], NVDA={"ageMs":30001})))
    print("DISDEX_READONLY_SEVEN_RUNNER_AUDIT_SELFTEST_PASS")

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--self-test", action="store_true")
    ap.add_argument("--no-write", action="store_true")
    ap.add_argument("--output", default="/var/lib/disdex/ops-audit/seven-runner-latest.json")
    args = ap.parse_args()
    if args.self_test:
        selftest()
        return 0
    value = audit()
    if not args.no_write:
        p = Path(args.output)
        p.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        os.chmod(p.parent, 0o700)
        tmp = None
        try:
            with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=p.parent,
                    prefix=".seven-runner-", suffix=".tmp", delete=False) as f:
                tmp = Path(f.name)
                json.dump(value, f, ensure_ascii=False, separators=(",", ":"))
                f.write("\n")
                f.flush()
                os.fsync(f.fileno())
            os.chmod(tmp, 0o600)
            os.replace(tmp, p)
        finally:
            if tmp and tmp.exists():
                tmp.unlink()
    print(json.dumps({"status": value["status"], "asOf": value["asOf"],
        "runnerCount": len(value["runners"]), "issues": value["issues"],
        "preorderRestrictions": value["preorderRestrictions"],
        "marginDependency": value["marginDependency"],
        "stockReference": value.get("stockReference"),
        "v52Market": value["v52Market"]}, ensure_ascii=False))
    return 0 if value["status"] == "PASS" else 2

if __name__ == "__main__":
    sys.exit(main())

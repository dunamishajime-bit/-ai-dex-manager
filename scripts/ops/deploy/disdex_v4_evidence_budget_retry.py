"""Retry this read-only V4 evidence job only for explicit local budget deferrals."""
import json
import re
import subprocess
import sys
import time
from pathlib import Path

SOURCE = "feb2a1de035ec3f504049398876c28ccef6136f4"
RELEASE = Path("/home/deploy/disdex-trading/releases") / SOURCE
COMMAND = [
    "/usr/bin/node", str(RELEASE / "node_modules/tsx/dist/cli.mjs"),
    str(RELEASE / "scripts/ops/root/disdex-v4-dynamic-evidence-refresh.ts"),
    "--sha", SOURCE, "--apply", "--lease",
    f"/var/lib/disdex/unified-deploy/refresh-leases/v4/{SOURCE}.json",
]
LOCAL_DEFERRAL = re.compile(r"ASTER_GLOBAL_RATE_BUDGET_SATURATED:([0-9]{1,4})")
COUNTERS = {"ordersSent": 0, "cancelsSent": 0, "positionChangesSent": 0}


def retry_delay(result):
    if result.returncode != 1:
        return None
    try:
        record = json.loads(result.stderr.strip())
    except ValueError:
        return None
    if not isinstance(record, dict):
        return None
    effects = record.get("tradingEffects")
    if (record.get("status") != "V4_DYNAMIC_EVIDENCE_REFRESH_BLOCKED" or record.get("readOnly") is not True
            or record.get("authorizesTrading") is not False or not isinstance(effects, dict)
            or any(type(effects.get(k)) is not int or effects[k] != 0 for k in COUNTERS)):
        return None
    reason = record.get("reason")
    wait = LOCAL_DEFERRAL.fullmatch(reason) if isinstance(reason, str) else None
    if wait and 0 < int(wait[1]) <= 8000:
        return (int(wait[1]) + 700) / 1000
    return None


def run_refresh(run=subprocess.run, sleep=time.sleep, monotonic=time.monotonic):
    deadline = monotonic() + 45
    for attempt in range(3):
        result = run(COMMAND, cwd=RELEASE, capture_output=True, text=True)
        delay = retry_delay(result)
        if delay is None or attempt == 2 or monotonic() + delay >= deadline:
            return result
        print(json.dumps({"status": "V4_DYNAMIC_EVIDENCE_REFRESH_DEFERRED_LOCAL_BUDGET",
                          "attempt": attempt + 1, "delayMs": round(delay * 1000),
                          "readOnly": True, "authorizesTrading": False, "tradingEffects": COUNTERS}), flush=True)
        sleep(delay)


if __name__ == "__main__":
    result = run_refresh()
    sys.stdout.write(result.stdout)
    sys.stderr.write(result.stderr)
    sys.exit(result.returncode)

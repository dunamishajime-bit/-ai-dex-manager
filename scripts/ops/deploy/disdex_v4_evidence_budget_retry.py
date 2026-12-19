"""Retry this read-only V4 evidence job only for explicit local budget deferrals."""
import json
import re
import subprocess
import sys
import time
from pathlib import Path

SOURCE = "feb2a1de035ec3f504049398876c28ccef6136f4"
RECOVERED_SOURCE = "c2ba5e184b37fb191dda508ca64a27b815f8dd49"
QUOTE_WAIT_SOURCE = "802717a8986f9207257d8b724539c55c07e499e9"
H48_CERTIFICATE_RETRY_SOURCE = "df6aee89bf0243cef89ee741a53858129a9647ec"
BUDGET_PRIORITY_RECOVERY_SOURCE = "0d63db5d3bb1b39bbdaf29d00a0f7e921a6e408d"
PEER_REVIEW_RECOVERY_SOURCE = "9a9987e6c855a942212d82c1f5715346da8efb9a"
API_WAIT_REDUCTION_SOURCE = "8d871a78f3c1632678d833653d3d91b9283b8ce2"
IDLE_STALE_RECOVERY_SOURCE = "e827bea3f1865967e3871e321a4c3c6b4e60cf37"
ENTRY_HOLD_RECOVERY_SOURCE = "19a179afc7a882acf0d5fa12cf296520682a03bb"
ENTRY_ROUNDTRIP_RECOVERY_SOURCE = "24d3bd0ccc739e02a01a1e9c1794aed7f77c1572"
RELEASE_ROOT = Path("/home/deploy/disdex-trading/releases")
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


def run_refresh(run=subprocess.run, sleep=time.sleep, monotonic=time.monotonic, *, source=SOURCE):
    if source not in (SOURCE, RECOVERED_SOURCE, QUOTE_WAIT_SOURCE, H48_CERTIFICATE_RETRY_SOURCE,
                      BUDGET_PRIORITY_RECOVERY_SOURCE, PEER_REVIEW_RECOVERY_SOURCE, API_WAIT_REDUCTION_SOURCE,
                      IDLE_STALE_RECOVERY_SOURCE, ENTRY_HOLD_RECOVERY_SOURCE,
                      ENTRY_ROUNDTRIP_RECOVERY_SOURCE):
        raise ValueError("V4_EVIDENCE_RETRY_SOURCE_INVALID")
    release = RELEASE_ROOT / source
    command = [
        "/usr/bin/node", str(release / "node_modules/tsx/dist/cli.mjs"),
        str(release / "scripts/ops/root/disdex-v4-dynamic-evidence-refresh.ts"),
        "--sha", source, "--apply", "--lease",
        f"/var/lib/disdex/unified-deploy/refresh-leases/v4/{source}.json",
    ]
    deadline = monotonic() + 45
    for attempt in range(3):
        result = run(command, cwd=release, capture_output=True, text=True)
        delay = retry_delay(result)
        if delay is None or attempt == 2 or monotonic() + delay >= deadline:
            return result
        print(json.dumps({"status": "V4_DYNAMIC_EVIDENCE_REFRESH_DEFERRED_LOCAL_BUDGET",
                          "attempt": attempt + 1, "delayMs": round(delay * 1000),
                          "readOnly": True, "authorizesTrading": False, "tradingEffects": COUNTERS}), flush=True)
        sleep(delay)


if __name__ == "__main__":
    if len(sys.argv) > 2:
        sys.exit("V4_EVIDENCE_RETRY_SOURCE_INVALID")
    try:
        result = run_refresh(source=sys.argv[1] if len(sys.argv) == 2 else SOURCE)
    except ValueError as error:
        sys.exit(str(error))
    sys.stdout.write(result.stdout)
    sys.stderr.write(result.stderr)
    sys.exit(result.returncode)

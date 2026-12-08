"""Optional V52 participant in the existing Node-compatible weighted budget."""
from contextlib import contextmanager
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import json
import math
import os
from pathlib import Path
import stat
import time
from urllib.parse import urlsplit
from uuid import uuid4

SWITCH = Path("/etc/disdex/aster-reserve-safety-capacity")
SCHEMA = "disdex-aster-rate-budget/v1"
HOSTS = {"fapi.asterdex.com", "fapi3.asterdex.com"}
FRACTION = {"MARKET_DATA": 0.2, "RISK_READ": 0.7, "RECONCILIATION": 0.7,
            "NEW_EXPOSURE": 0.25, "PROTECTIVE": 1}
LEGACY = {"MARKET_DATA": 0.6, "RISK_READ": 0.7, "RECONCILIATION": 0.8,
          "NEW_EXPOSURE": 0.8, "PROTECTIVE": 1}


def budget_for(url):
    endpoint = urlsplit(url)
    name = os.environ.get("DISDEX_ASTER_GLOBAL_RATE_BUDGET_PATH", "").strip()
    if not name or endpoint.scheme != "https" or endpoint.hostname not in HOSTS:
        return None
    try:
        meta = SWITCH.lstat()
        if (stat.S_ISREG(meta.st_mode) and meta.st_uid == 0 and not meta.st_mode & 0o022
                and meta.st_size <= 16 and SWITCH.read_text().strip() == "enabled"):
            return Path(name)
    except OSError:
        pass
    return None


def request_class(method, url, params):
    path = urlsplit(url).path
    if method in {"POST", "PUT", "DELETE"}:
        reducing = any(str(params.get(key)).lower() == "true" for key in ("reduceOnly", "closePosition"))
        return ("PROTECTIVE" if reducing or method == "DELETE" else "NEW_EXPOSURE",
                1 if path in {"/fapi/v3/order", "/fapi/v3/allOpenOrders", "/fapi/v3/leverage", "/fapi/v3/marginType"} else 100)
    if path in {"/fapi/v3/balance", "/fapi/v3/positionRisk", "/fapi/v3/account"}:
        return "RECONCILIATION", 5
    if path == "/fapi/v3/openOrders":
        return "RECONCILIATION", 1 if params.get("symbol") else 40
    if path == "/fapi/v3/order":
        return "RECONCILIATION", 1
    if path in {"/fapi/v3/ping", "/fapi/v3/exchangeInfo"}:
        return "MARKET_DATA", 1
    limit = int(params.get("limit") or 20)
    if path == "/fapi/v1/depth":
        return "MARKET_DATA", 2 if limit <= 50 else 5 if limit <= 100 else 10 if limit <= 500 else 20
    if path == "/fapi/v1/aggTrades":
        return "MARKET_DATA", 20
    return "MARKET_DATA", 100


def _now_ms():
    return time.time_ns() // 1_000_000


@contextmanager
def _lock(path, timeout_ms):
    lock = Path(str(path) + ".lock")
    owner = lock / "owner.json"
    token = uuid4().hex
    record = {"schema": "disdex-aster-rate-budget-lock/v1", "pid": os.getpid(),
              "createdAt": _now_ms(), "token": token}
    try:
        tick = Path("/proc/self/stat").read_text().rsplit(")", 1)[1].split()[19]
        record["processStartTicks"] = tick
    except (OSError, IndexError):
        pass
    deadline = time.monotonic() + timeout_ms / 1000
    while True:
        try:
            lock.mkdir(mode=0o700)
            break
        except FileExistsError:
            if time.monotonic() >= deadline:
                raise RuntimeError("ASTER_GLOBAL_RATE_BUDGET_LOCK_TIMEOUT") from None
            time.sleep(0.005)
    try:
        owner.write_text(json.dumps(record), encoding="utf-8")
        yield
    finally:
        # Node's generation-aware lock recovery handles a dead Python owner.
        # Never unlink another writer's generation.
        try:
            if json.loads(owner.read_text())["token"] == token:
                released = Path(str(lock) + ".released." + token)
                lock.rename(released)
                (released / "owner.json").unlink()
                released.rmdir()
        except FileNotFoundError:
            pass


def _cursor(path):
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return 0
    except (ValueError, UnicodeError):
        raise RuntimeError("ASTER_GLOBAL_RATE_BUDGET_MALFORMED") from None
    value = state.get("nextAllowedAt") if isinstance(state, dict) else None
    if not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0 or state.get("schema") != SCHEMA:
        raise RuntimeError("ASTER_GLOBAL_RATE_BUDGET_MALFORMED")
    return value


def _write(path, cursor, now, **fields):
    temporary = Path(str(path) + "." + uuid4().hex + ".tmp")
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o660)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            if hasattr(os, "fchmod"):
                os.fchmod(handle.fileno(), 0o660)
            if hasattr(os, "geteuid") and os.geteuid() == 0:
                parent = path.parent.stat()
                os.fchown(handle.fileno(), parent.st_uid, parent.st_gid)
            json.dump({"schema": SCHEMA, "nextAllowedAt": cursor, "updatedAt": now, "pid": os.getpid(), **fields}, handle)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def wait_for_capacity(path, priority, weight):
    try:
        interval = max(1, min(1000, int(float(os.environ.get("DISDEX_ASTER_GLOBAL_MIN_INTERVAL_MS", "50")))))
        max_queue = max(interval, min(30000, int(float(os.environ.get("DISDEX_ASTER_GLOBAL_MAX_QUEUE_MS", "5000")))))
    except (ValueError, OverflowError):
        raise RuntimeError("ASTER_GLOBAL_RATE_BUDGET_CONFIG_INVALID") from None
    cost = interval * weight
    horizon = min(max(1, int(max_queue * LEGACY[priority])), max(1, int(max_queue * FRACTION[priority]), cost))
    with _lock(path, horizon):
        now = _now_ms()
        wait = max(0, _cursor(path) - now)
        projected = wait + cost
        if projected > horizon:
            raise RuntimeError(f"ASTER_GLOBAL_RATE_BUDGET_SATURATED:{math.ceil(projected)}")
        _write(path, now + projected, now, lastPriority=priority)
    if wait:
        time.sleep(wait / 1000)


def record_venue_cooldown(path, status, retry_after):
    delay = 120_000 if status == 418 else 60_000
    try:
        delay = max(delay, math.ceil(float(retry_after) * 1000))
    except (TypeError, ValueError, OverflowError):
        try:
            delay = max(delay, math.ceil((parsedate_to_datetime(retry_after) - datetime.now(timezone.utc)).total_seconds() * 1000))
        except (TypeError, ValueError, OverflowError):
            pass
    with _lock(path, 2000):
        now = _now_ms()
        until = max(_cursor(path), now + delay)
        _write(path, until, now, cooldownUntil=until, lastRateLimitStatus=status)

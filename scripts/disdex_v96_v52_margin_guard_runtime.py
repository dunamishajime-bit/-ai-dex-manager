from __future__ import annotations

import argparse
import fcntl
import json
import os
import signal
import stat
import time
from pathlib import Path
from typing import List

import disdex_v13d_v11eq_stock_live_engine as base
from disdex_v96_v52_margin_guard import (
    EMERGENCY_FLATTEN_ATTEMPTS,
    EMERGENCY_RECONCILIATION_DELAY_SECONDS,
    MarginGuard,
    active_managed_positions,
    quantity_text_from_position,
)
from disdex_v96_v52_margin_risk_policy import WARNING_POLL_INTERVAL_MS

EMERGENCY_LOCK_WAIT_SECONDS = 25.0


def exposure_may_have_changed(shared: Path) -> bool:
    """Local hints only shorten a sleep. They never authorize an order or replace a signed observation."""
    try:
        for filename, key in (("pending-exposure.json", "entries"), ("resident-stop-observation.json", "positions")):
            fd = os.open(shared / filename, os.O_RDONLY | getattr(os, "O_NONBLOCK", 0)
                         | getattr(os, "O_NOFOLLOW", 0))
            with os.fdopen(fd, "rb") as stream:
                if not stat.S_ISREG(os.fstat(fd).st_mode):
                    return True
                raw = stream.read(2_000_001)
            if len(raw) > 2_000_000:
                return True
            record = json.loads(raw)
            rows = record[key]
            if not isinstance(rows, list):
                return True
            if key == "entries":
                if any(not isinstance(row, dict) or row.get("status") != "RELEASED" for row in rows):
                    return True
            elif rows or record.get("ok") is not True or record.get("orphanStops") != []:
                return True
        return False
    except (KeyError, OSError, ValueError, TypeError, RecursionError):
        return True


class SerializedMarginGuard(MarginGuard):
    def __init__(self, mode: str):
        super().__init__(mode)
        self.emergency_lock_path = self.state_root / "emergency-flatten.lock"

    def _acquire_emergency_lock(self):
        self.emergency_lock_path.parent.mkdir(parents=True, exist_ok=True)
        handle = self.emergency_lock_path.open("a+")
        deadline = time.monotonic() + EMERGENCY_LOCK_WAIT_SECONDS
        while True:
            try:
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                return handle
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    handle.close()
                    raise RuntimeError("Timed out waiting for the serialized emergency-flatten lock")
                time.sleep(0.25)

    def emergency_flatten_managed(self, decision: dict) -> dict:
        if not self.live:
            return super().emergency_flatten_managed(decision)

        lock_handle = self._acquire_emergency_lock()
        try:
            managed_symbols = self.managed_symbols()
            active_positions = active_managed_positions(self.positions(managed_symbols), managed_symbols)
            if not active_positions:
                result = {
                    "status": "CONCURRENT_FLATTEN_ALREADY_COMPLETED",
                    "cancelRequestsSent": 0,
                    "reduceOnlyOrdersSent": 0,
                    "fillResults": [],
                    "remainingManagedPositions": [],
                    "ordersSent": False,
                    "cancelSent": False,
                    "positionChangesSent": False,
                }
                result["emergencyEvidence"] = self.record_emergency_flatten_evidence(result)
                return result

            cancel_requests = 0
            reduce_only_orders = 0
            fill_results: list[dict] = []
            cancellation_errors: list[dict] = []
            order_errors: list[dict] = []
            managed = set(managed_symbols)

            open_orders = self.client.open_orders()
            symbols_with_orders = sorted({
                str(row.get("symbol") or "").upper()
                for row in open_orders
                if str(row.get("symbol") or "").upper() in managed
            })
            for symbol in symbols_with_orders:
                try:
                    self.client.cancel_all(symbol)
                    cancel_requests += 1
                except Exception as error:
                    cancellation_errors.append({"symbol": symbol, "error": str(error)})

            remaining: List[dict] = []
            sequence = 0
            for attempt in range(1, EMERGENCY_FLATTEN_ATTEMPTS + 1):
                remaining = active_managed_positions(self.positions(managed_symbols), managed_symbols)
                if not remaining:
                    break
                for row in remaining:
                    sequence += 1
                    symbol = str(row.get("symbol") or "").upper()
                    quantity = base.finite(row.get("positionAmt"))
                    side = "SELL" if quantity > 0 else "BUY"
                    client_id = (
                        f"mg-{attempt}-{sequence}-{symbol.lower()}-{int(time.time() * 1000)}"
                    )[:36]
                    try:
                        raw = self.client._signed("POST", "/fapi/v3/order", {
                            "symbol": symbol,
                            "side": side,
                            "type": "MARKET",
                            "quantity": quantity_text_from_position(row),
                            "positionSide": "BOTH",
                            "reduceOnly": "true",
                            "newClientOrderId": client_id,
                            "newOrderRespType": "RESULT",
                        })
                        reduce_only_orders += 1
                        fill_results.append({
                            "attempt": attempt,
                            "sequence": sequence,
                            "symbol": symbol,
                            "side": side,
                            "clientOrderId": str(raw.get("clientOrderId") or client_id),
                            "orderId": raw.get("orderId"),
                            "status": str(raw.get("status") or "UNKNOWN"),
                            "executedQty": str(raw.get("executedQty") or "0"),
                            "averagePrice": str(raw.get("avgPrice") or "0"),
                        })
                    except Exception as error:
                        order_errors.append({
                            "attempt": attempt,
                            "sequence": sequence,
                            "symbol": symbol,
                            "side": side,
                            "clientOrderId": client_id,
                            "error": str(error),
                        })
                time.sleep(EMERGENCY_RECONCILIATION_DELAY_SECONDS)

            remaining = active_managed_positions(self.positions(managed_symbols), managed_symbols)
            result = {
                "status": "PASS" if not remaining else "FAILED_REMAINING_POSITIONS",
                "serializedEmergencyAction": True,
                "stage": decision.get("stage"),
                "maintenanceMarginRatioPct": decision.get("maintenanceMarginRatioPct"),
                "minimumLiquidationBufferPct": decision.get("minimumLiquidationBufferPct"),
                "cancelRequestsSent": cancel_requests,
                "reduceOnlyOrdersSent": reduce_only_orders,
                "fillResults": fill_results,
                "cancellationErrors": cancellation_errors,
                "orderErrors": order_errors,
                "remainingManagedPositions": [
                    {
                        "symbol": str(row.get("symbol") or "").upper(),
                        "positionAmt": str(row.get("positionAmt") or "0"),
                        "markPrice": str(row.get("markPrice") or "0"),
                        "liquidationPrice": str(row.get("liquidationPrice") or "0"),
                    }
                    for row in remaining
                ],
                "ordersSent": reduce_only_orders > 0,
                "cancelSent": cancel_requests > 0,
                "positionChangesSent": reduce_only_orders > 0,
            }
            print(json.dumps({
                "event": "serialized-margin-guard-emergency-flatten-result",
                **result,
            }, ensure_ascii=False, separators=(",", ":")), flush=True)
            if remaining:
                raise RuntimeError(
                    "Serialized Margin Guard emergency flatten left managed positions: "
                    + ",".join(str(row.get("symbol") or "") for row in remaining)
                )
            result["emergencyEvidence"] = self.record_emergency_flatten_evidence(result)
            return result
        finally:
            fcntl.flock(lock_handle.fileno(), fcntl.LOCK_UN)
            lock_handle.close()

    def _kill_switch_requests_flatten(self) -> bool:
        row = base.read_json(self.kill_switch_path, {}) or {}
        return row.get("active") is True and row.get("action") == "FLATTEN_MANAGED"

    def _flatten_for_existing_kill_switch(self) -> dict:
        decision = base.read_json(self.state_path, {}) or {
            "stage": "KILL_SWITCH",
            "maintenanceMarginRatioPct": None,
            "minimumLiquidationBufferPct": None,
        }
        return self.emergency_flatten_managed(decision)

    def _wait_without_account_calls(self, interval_ms: int, *, interrupt_on_kill_switch: bool) -> bool:
        """Wait without authenticated API calls.

        Returns True when a newly active local Kill Switch should interrupt a healthy wait.
        """
        started = base.now_ms()
        deadline = started + max(1_000, int(interval_ms))
        check_after = started + WARNING_POLL_INTERVAL_MS
        while not self.stop_requested and base.now_ms() < deadline:
            if interrupt_on_kill_switch and self._kill_switch_requests_flatten():
                return True
            if (interrupt_on_kill_switch and self.live and interval_ms > WARNING_POLL_INTERVAL_MS
                    and base.now_ms() >= check_after):
                if exposure_may_have_changed(self.state_root.parent):
                    break
                check_after = base.now_ms() + 5_000
            remaining_seconds = max(0.0, (deadline - base.now_ms()) / 1000.0)
            time.sleep(min(1.0, remaining_seconds))
        return False

    def run(self, daemon: bool) -> None:
        self.lock.acquire()
        try:
            while not self.stop_requested:
                if self._kill_switch_requests_flatten():
                    try:
                        self._flatten_for_existing_kill_switch()
                    except Exception as error:
                        self.handle_failure(error)
                    if not daemon:
                        break
                    # Kill Switch state is local and latched. Do not tight-loop account APIs
                    # after managed positions have already been reconciled flat.
                    self._wait_without_account_calls(
                        WARNING_POLL_INTERVAL_MS,
                        interrupt_on_kill_switch=False,
                    )
                    continue

                try:
                    decision = self.evaluate_once(write_state=True, allow_kill_switch=True)
                except Exception as error:
                    decision = self.handle_failure(error)
                if not daemon:
                    break
                interval = int(decision.get("pollIntervalMs") or WARNING_POLL_INTERVAL_MS)
                self._wait_without_account_calls(
                    interval,
                    interrupt_on_kill_switch=True,
                )
        finally:
            self.lock.release()


def self_test() -> None:
    import tempfile
    from unittest.mock import patch

    assert EMERGENCY_LOCK_WAIT_SECONDS < 30
    guard = object.__new__(SerializedMarginGuard)
    assert isinstance(guard, MarginGuard)
    assert hasattr(SerializedMarginGuard, "_wait_without_account_calls")
    with tempfile.TemporaryDirectory() as folder:
        shared = Path(folder)
        pending = shared / "pending-exposure.json"
        observed = shared / "resident-stop-observation.json"
        guard.stop_requested, guard.live, guard.state_root = False, True, shared / "margin-risk"
        assert exposure_may_have_changed(shared)
        pending.write_text('{"entries":[{"status":"RELEASED"}]}')
        observed.write_text('{"positions":[],"orphanStops":[],"ok":true}')
        assert not exposure_may_have_changed(shared)

        def elapsed(kill=False, interrupt=True):
            clock = [0]
            def advance(seconds):
                clock[0] += int(seconds * 1000)
            with patch.object(base, "now_ms", side_effect=lambda: clock[0]), patch.object(time, "sleep", side_effect=advance), \
                 patch.object(guard, "_kill_switch_requests_flatten", return_value=kill):
                result = guard._wait_without_account_calls(300_000, interrupt_on_kill_switch=interrupt)
            return clock[0], result

        assert elapsed() == (300_000, False)
        assert elapsed(kill=True) == (0, True)
        pending.write_text('{"entries":[{"status":"RESERVED"}]}')
        assert elapsed() == (60_000, False)
        pending.write_text('{"entries":[]}')
        observed.write_text('{"positions":[{}],"orphanStops":[],"ok":true}')
        assert elapsed() == (60_000, False)
        assert elapsed(interrupt=False) == (300_000, False)
        observed.write_text('invalid')
        assert elapsed() == (60_000, False)
    print("V96/V52 serialized Margin Guard runtime self-test: PASS")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=("paper", "live"), default="paper")
    parser.add_argument("--daemon", action="store_true")
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--emergency-once", action="store_true")
    parser.add_argument("--preflight-readonly", action="store_true")
    parser.add_argument("--preorder-check", action="store_true")
    parser.add_argument("--symbol")
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args()
    if args.self_test:
        self_test()
        return 0
    guard = SerializedMarginGuard(args.mode)
    signal.signal(signal.SIGINT, lambda *_: setattr(guard, "stop_requested", True))
    signal.signal(signal.SIGTERM, lambda *_: setattr(guard, "stop_requested", True))
    if args.emergency_once:
        if not guard._kill_switch_requests_flatten():
            print(json.dumps({
                "status": "NO_ACTIVE_FLATTEN_KILL_SWITCH",
                "ordersSent": False,
                "cancelSent": False,
                "positionChangesSent": False,
            }, separators=(",", ":")))
            return 0
        result = guard._flatten_for_existing_kill_switch()
        print(json.dumps({
            "status": "EMERGENCY_FLATTEN_ONCE_COMPLETE",
            **result,
        }, ensure_ascii=False, separators=(",", ":")))
        return 0
    if args.preflight_readonly:
        print(json.dumps(
            guard.require_healthy(write_state=False, allow_kill_switch=False, requested_symbol=args.symbol),
            ensure_ascii=False,
            separators=(",", ":"),
        ))
        return 0
    if args.preorder_check:
        print(json.dumps(
            guard.require_healthy(write_state=True, allow_kill_switch=True, requested_symbol=args.symbol),
            ensure_ascii=False,
            separators=(",", ":"),
        ))
        return 0
    guard.run(args.daemon and not args.once)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

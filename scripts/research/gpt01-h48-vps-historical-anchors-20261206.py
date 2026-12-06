"""Corroborate pinned VPS archives against conditional MTM; never certify history."""
import argparse
import bisect
import hashlib
import json
import re
from collections import defaultdict
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from fractions import Fraction
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SOURCE_DIR = "vps-financial-lineage-review-20261206/historical-sources"
POINTS = "mtm-1m-review-20261205/private-conditional-1m-mtm.json"
POINTS_PIN = "f29f065a001b66eef45a14317cc7ed30adfde3478c349b4f3681acc21cc579a7"
EVENTS = "historical-account-anchor-review-20261204/private-relative-account-events.json"
EVENTS_PIN = "e2f61d3d78f417bfe1f0dfc82aa30f9852f41aa49389402f2d0c20d9b5ae3deb"
DIAGNOSTICS = (
    "a6711b1a25f0712b43a7b6aaa1a85a02fcdd99b8a3d106311ca9c928ad2ffba2",
    "fef150d99d1151167241aadd47cf085ff1e5ef6706e2192b8e9378f298093fd4",
    "15a1c7766a8fc3b503987513fc78203bc64551ce3f3cee246666c70f73a9cb25",
    "71ecfd343d720f9e46ccba487d27e92ce4fd357b5c65286a2c0a2667e411ec16",
    "b05ae1602abaa17f849cefbb998b015a7c70346d60cd18a9af4bcca74861ee12",
    "fb689d7a013ee31531ac3dc724aee431a9a70923d22a62483270b0d1af248515",
    "e981a1fa2b48a596c9a2437ab41fe5ac678ede0c7851d751f963f1a20ee3b0b1",
    "db6be18ffa4960b05864474de90876909bd93743d70ef873c2688ad0378ced8b",
)
NATIVE = (
    "d34294ac989a1796a9835f22e0b61a6c1a57bcc51113504698843095b2ab3e83",
    "55f32d6b9a668b2aa64912c5b07174c3da0341cccfbd3c3397eb09674bcf2f33",
    "6fadc9a836ad1aba41bf977cf00a0dc513c72b91654fb53f97bd19427cc2f0de",
    "30578c0b8dcb9bef3e1e0ade511f3254a5fa23d0ea6b3279ab5290d7f2ce0b74",
    "fbb6d11c194d02f759261377eb8460ab90ece7eee1ded53e5e21310abf48c989",
    "404f73c731c4967676e90597aaf5c246e7f0c58f36305f6e925c552d20fcd577",
    "dca31c3b5f5a3eb5ced0f17bc414ffe95051547a6c61731347ee362b869d3b5a",
)
SUCCESS_LOG = "6725ec6edf88a8ee7fa7238b5982d6f46dd6a5e7594ba061efde6076ca2f2458"
FAILED_LOG = "d1ad54d16124e527bd443b710eaa3f33270763923bc552290dc16b8696b11563"
MAX_CLOCK_DIFFERENCE_MS = 5000  # Fixed-batch comparison scope, not a certification rule.


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def object_without_duplicates(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, "duplicate JSON key")
        result[key] = value
    return result


def reject_constant(_):
    raise ValueError("non-finite JSON constant")


def strict_json(raw):
    return json.loads(raw, object_pairs_hook=object_without_duplicates,
                      parse_float=Decimal, parse_constant=reject_constant)


def checked_raw(raw, pin):
    require(hashlib.sha256(raw).hexdigest() == pin, "source digest mismatch")
    return raw


def number(value):
    require(type(value) in (int, str, Decimal), "invalid numeric type")
    if isinstance(value, str):
        require(re.fullmatch(r"-?(?:0|[1-9]\d*)(?:\.\d+)?(?:[eE][+-]?\d+)?", value)
                is not None, "invalid decimal representation")
    try:
        decimal = Decimal(value)
        require(decimal.is_finite(), "non-finite decimal")
        return Fraction(decimal)
    except (InvalidOperation, OverflowError):
        raise ValueError("invalid decimal") from None


def derived_wallet(value):
    """The conditional MTM writer may serialize Fraction values as integer ratios."""
    if isinstance(value, str) and "/" in value:
        require(re.fullmatch(r"(?:0|-?[1-9]\d*)/[1-9]\d*", value) is not None,
                "invalid derived wallet rational")
        numerator, denominator = (int(part) for part in value.split("/"))
        return Fraction(numerator, denominator)
    return number(value)


def timestamp(value):
    require(type(value) is int and value > 0, "invalid timestamp")
    return value


def utc(value):
    return datetime.fromtimestamp(value / 1000, timezone.utc).isoformat()


def prepare_replay(points, events):
    require(isinstance(points, dict) and isinstance(events, dict), "derived objects")
    require(points.get("formalDdAdmissible") is False
            and points.get("officialAccountObservation") is False
            and all(events.get(k) is False for k in (
                "formalDdAdmissible", "openingPositionKnown", "openingWalletKnown",
                "completeExternalFlowWindow")), "conditional authority flags")
    rows = points.get("points")
    require(isinstance(rows, list) and len(rows) >= 2, "minute points missing")
    times = []
    for row in rows:
        require(isinstance(row, dict), "minute row type")
        t = timestamp(row.get("time"))
        require(t % 60000 == 0, "minute alignment")
        require(not times or t - times[-1] == 60000, "minute grid discontinuity")
        require(type(row.get("positionCount")) is int and row["positionCount"] >= 0,
                "minute position count")
        derived_wallet(row.get("walletUSDT"))
        times.append(t)
    start, end = timestamp(events.get("start")), timestamp(events.get("endExclusive"))
    require(start <= times[0] < times[-1] < end, "derived coverage")
    captured = events.get("events")
    require(isinstance(captured, list) and captured, "captured events missing")
    event_times, fills = [], []
    for row in captured:
        require(isinstance(row, dict), "event row type")
        t = timestamp(row.get("time"))
        require(start <= t < end, "event outside coverage")
        require(row.get("kind") in ("FILL", "FUNDING", "REBATE"), "event kind")
        event_times.append(t)
        if row["kind"] == "FILL":
            symbol = row.get("symbol")
            require(isinstance(symbol, str) and 0 < len(symbol) <= 64, "fill symbol")
            quantity = number(row.get("signedQuantity"))
            require(quantity != 0, "zero signed fill")
            fills.append((t, symbol, quantity))
    return {"rows": rows, "times": times, "events": event_times, "fills": fills,
            "start": start, "end": end}


def normalize_account(value, native=False):
    require(isinstance(value, dict), "account object")
    status = "SIGNED_FLAT_READONLY_VERIFIED" if native else "ASTER_READONLY_ACCOUNT_DIAGNOSTIC_PASS"
    require(value.get("status") == status, "account status")
    require(all(type(value.get(k)) is int and value[k] == 0 for k in (
        "ordersSent", "cancelsSent", "positionChangesSent")), "mutation counters")
    if native:
        require(value.get("schema") == "disdex-orphan-lock-native-get/v1", "native schema")
        local_time = timestamp(value.get("capturedAt"))
        require(timestamp(value.get("startedAt")) <= local_time, "native observation interval")
    else:
        local_time = timestamp(value.get("observedAt"))
    venue_time = timestamp(value.get("venueTime"))
    require(abs(local_time - venue_time) <= MAX_CLOCK_DIFFERENCE_MS, "batch clock scope")
    balances = value.get("balances" if native else "usdtBalance")
    require(isinstance(balances, list) and balances, "balance array")
    if native:
        assets, selected = set(), []
        for row in balances:
            require(isinstance(row, dict), "balance row")
            asset = row.get("asset")
            require(isinstance(asset, str) and asset and asset not in assets, "duplicate or invalid asset")
            assets.add(asset)
            number(row.get("balance"))
            if asset == "USDT":
                selected.append(row)
    else:
        selected = balances
    require(len(selected) == 1 and isinstance(selected[0], dict), "USDT scope")
    wallet = number(selected[0].get("balance"))
    positions, orders = value.get("positions"), value.get("openOrders")
    require(isinstance(positions, list) and isinstance(orders, list), "position/order arrays")
    seen, active = set(), {}
    for row in positions:
        require(isinstance(row, dict), "position row")
        symbol, side = row.get("symbol"), row.get("positionSide")
        require(isinstance(symbol, str) and 0 < len(symbol) <= 64, "position symbol")
        require(side in ("BOTH", "LONG", "SHORT"), "position side")
        require((symbol, side) not in seen, "duplicate position row")
        seen.add((symbol, side))
        quantity = number(row.get("positionAmt"))
        if quantity:
            require(side == "BOTH" and symbol not in active, "nonzero position mode or duplicate")
            active[symbol] = quantity
    if native:
        require(not active and not orders, "native flat claim contradicted")
    return {"localTime": local_time, "venueTime": venue_time, "wallet": wallet,
            "positions": active, "positionRows": len(positions), "openOrders": len(orders)}


def compare_account(account, replay):
    brackets = []
    for t in (account["localTime"], account["venueTime"]):
        i = bisect.bisect_right(replay["times"], t)
        require(0 < i < len(replay["times"])
                and replay["times"][i-1] < t < replay["times"][i], "strict minute bracket")
        brackets.append(replay["rows"][i-1:i+1])
    low = min(rows[0]["time"] for rows in brackets)
    high = max(rows[1]["time"] for rows in brackets)
    require(replay["start"] <= low < high < replay["end"], "account outside event coverage")
    require(not any(low <= t <= high for t in replay["events"]), "captured event in union bracket")
    for t, rows in zip((account["localTime"], account["venueTime"]), brackets):
        position = defaultdict(Fraction)
        for at, symbol, quantity in replay["fills"]:
            if at <= t:
                position[symbol] += quantity
        position = {symbol: quantity for symbol, quantity in position.items() if quantity}
        require(position == account["positions"], "conditional signed position mismatch")
        for row in rows:
            require(derived_wallet(row["walletUSDT"]) == account["wallet"], "conditional wallet mismatch")
            require(row["positionCount"] == len(position), "conditional position count mismatch")
    return {"observedAtUtc": utc(account["localTime"]), "venueTimeUtc": utc(account["venueTime"]),
            "clockDifferenceMs": abs(account["localTime"] - account["venueTime"]),
            "walletBracketComparisons": 4, "walletExactMatches": 4,
            "positionClockComparisons": 2, "positionExactMatches": 2,
            "reportedNonzeroPositions": len(account["positions"]),
            "storedPositionRows": account["positionRows"], "reportedOpenOrders": account["openOrders"],
            "capturedEventsInUnionBracket": 0,
            "conditionalMinuteTimes": sorted({row["time"] for rows in brackets for row in rows})}


def parse_success_log(raw):
    lines = raw.decode("utf-8").splitlines()
    require(len(lines) == 12, "mixed log framing")
    observations, last_time = [], 0
    for index in range(3):
        begin, at, payload, rc = lines[index*4:index*4+4]
        require(begin == "===CHECK_%d_BEGIN===" % (index+1) and rc == "RC=0", "mixed log frame status")
        require(re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", at) is not None, "mixed log clock")
        frame_at = int(datetime.fromisoformat(at.replace("Z", "+00:00")).timestamp()*1000)
        value = strict_json(payload)
        account = normalize_account(value)
        require(frame_at <= account["localTime"] and account["localTime"] > last_time, "mixed log observation ordering")
        last_time = account["localTime"]
        observations.append(account)
    return observations


def validate_failed_log(raw):
    require(b"ASTER_READONLY_ACCOUNT_DIAGNOSTIC_PASS" not in raw
            and b"Error: The service is no longer running: spawn " in raw
            and b"esbuild" in raw, "failed log classification")


def audit(root):
    root = root.resolve()
    require(root.is_dir() and not root.is_relative_to(REPO), "private root location")
    all_pins = DIAGNOSTICS + NATIVE + (SUCCESS_LOG, FAILED_LOG)
    require(len(all_pins) == len(set(all_pins)) == 17, "duplicate or missing source pin")
    def read(relative, pin, cap=2_000_000):
        path = (root / relative).resolve()
        require(path.is_relative_to(root) and path.is_file(), "private path escape or missing file")
        require(path.stat().st_size <= cap, "private source size limit")
        return checked_raw(path.read_bytes(), pin)
    points = strict_json(read(POINTS, POINTS_PIN, 100_000_000))
    events = strict_json(read(EVENTS, EVENTS_PIN, 10_000_000))
    replay = prepare_replay(points, events)
    require(len(replay["rows"]) == 109895 and len(replay["events"]) == 470, "pinned derived cardinality")
    reports = []
    for native, pins in ((False, DIAGNOSTICS), (True, NATIVE)):
        for pin in pins:
            value = strict_json(read(SOURCE_DIR + "/" + pin + ".json", pin))
            account = normalize_account(value, native)
            reports.append({"sourceSha256": pin, "classification":
                "ARCHIVED_NATIVE_GET_ARRAY_WRAPPER" if native else "ARCHIVED_NORMALIZED_DIAGNOSTIC",
                **compare_account(account, replay)})
    success = read(SOURCE_DIR + "/" + SUCCESS_LOG + ".jsonl", SUCCESS_LOG)
    require(len(success) == 2331, "pinned success log size")
    for index, account in enumerate(parse_success_log(success), 1):
        reports.append({"sourceSha256": SUCCESS_LOG, "sourceObservationOrdinal": index,
                        "classification": "ARCHIVED_NORMALIZED_DIAGNOSTIC_IN_FRAMED_STDOUT",
                        **compare_account(account, replay)})
    failed = read(SOURCE_DIR + "/" + FAILED_LOG + ".jsonl", FAILED_LOG)
    require(len(failed) == 4605, "pinned failed log size")
    validate_failed_log(failed)
    require(len(reports) == 18, "pinned observation cardinality")
    valid_pins = {x["sourceSha256"] for x in reports}
    distinct_times = {x["observedAtUtc"] for x in reports}
    distinct_clock_pairs = {(x["observedAtUtc"], x["venueTimeUtc"]) for x in reports}
    require(len(valid_pins) == 16, "pinned valid-source cardinality")
    return {"schema": "h48-gpt01-vps-historical-anchors/v1",
        "classification": "ARCHIVED_ACCOUNT_STATE_CORROBORATION_OF_CONDITIONAL_REPLAY_ONLY",
        "conditionalMtmSha256": POINTS_PIN, "relativeEventsSha256": EVENTS_PIN,
        "pinnedSourceFiles": len(set(all_pins)), "validUniqueSourceFiles": len(valid_pins),
        "comparedObservations": len(reports), "distinctObservationTimes": len(distinct_times),
        "duplicateObservationTimes": len(reports) - len(distinct_times),
        "distinctObservationClockPairs": len(distinct_clock_pairs),
        "duplicateObservationClockPairs": len(reports) - len(distinct_clock_pairs),
        "normalizedStandaloneObservations": 8, "nativeWrapperObservations": 7,
        "framedLogObservations": 3, "successLogUniqueFilesProcessed": 1,
        "walletExactMatches": sum(x["walletExactMatches"] for x in reports),
        "positionExactMatches": sum(x["positionExactMatches"] for x in reports),
        "distinctConditionalMinutePoints": len({t for x in reports for t in x["conditionalMinuteTimes"]}),
        "batchClockDifferenceLimitMs": MAX_CLOCK_DIFFERENCE_MS,
        "firstObservationUtc": min(x["observedAtUtc"] for x in reports),
        "lastObservationUtc": max(x["observedAtUtc"] for x in reports),
        "comparisons": sorted(reports, key=lambda x: x["observedAtUtc"]),
        "excludedSources": [{"sourceSha256": FAILED_LOG, "reason": "ESBUILD_STARTUP_ERROR_NO_ACCOUNT_OBSERVATION"}],
        "formalDdAdmissible": False, "ownerCertified": False, "historicalOpeningStateVerified": False,
        "historicalModeVerified": False, "financialInheritanceVerified": False,
        "officialAccountObservation": False, "orderAuthority": False, "resetAllowed": False,
        "limitations": [
            "Normalized diagnostics or archived API-array wrappers, not preserved HTTP transport response originals.",
            "Clock screening is specific to this pinned batch; it does not define formal evidence admissibility or atomic acquisition.",
            "The two clocks and minute brackets are comparison checks, not independent observations.",
            "Position replay assumes zero opening positions and only the 470 captured events; complete history and external flows remain unproved.",
            "Wallet and signed quantities only: entry cost, mark price, unrealized PnL, non-USDT value and open-order identity are not verified.",
            "Timestamp corroboration does not establish account inception, uninterrupted account observations, Runner ownership or old-V12 financial inheritance.",
            "The successful log is pinned and processed once; copies of the same source must not add observations.",
            "No formal DD certification, order authorization, accounting reset or production change is granted."]}


def selftest():
    from copy import deepcopy
    points = {"formalDdAdmissible": False, "officialAccountObservation": False, "points": [
        {"time": t, "walletUSDT": "10.00000001", "positionCount": 1} for t in (60000, 120000)]}
    events = {"formalDdAdmissible": False, "openingPositionKnown": False, "openingWalletKnown": False,
              "completeExternalFlowWindow": False, "start": 1, "endExclusive": 180000,
              "events": [{"time": 1000, "kind": "FILL", "symbol": "TESTUSDT", "signedQuantity": "-2.00000001"}]}
    diagnostic = {"status": "ASTER_READONLY_ACCOUNT_DIAGNOSTIC_PASS", "observedAt": 90000,
        "venueTime": 89000, "ordersSent": 0, "cancelsSent": 0, "positionChangesSent": 0,
        "usdtBalance": [{"balance": "10.00000001"}], "openOrders": [{}],
        "positions": [{"symbol": "TESTUSDT", "positionSide": "BOTH", "positionAmt": "-2.00000001"}]}
    count = 0
    def pass_case(call):
        nonlocal count
        call(); count += 1
    def reject(call):
        nonlocal count
        try:
            call()
        except ValueError:
            count += 1
        else:
            raise ValueError("negative fixture accepted")
    def compare(d=diagnostic, p=points, e=events, native=False):
        return compare_account(normalize_account(d, native), prepare_replay(p, e))
    pass_case(lambda: require(compare()["walletExactMatches"] == 4, "positive fixture"))
    for sign in ("", "-"):
        p = deepcopy(points)
        for row in p["points"]:
            row["walletUSDT"] = sign + "1000000001/100000000"
        d = deepcopy(diagnostic); d["usdtBalance"][0]["balance"] = sign + "10.00000001"
        pass_case(lambda d=d, p=p: require(compare(d, p)["walletExactMatches"] == 4,
                                          "derived rational wallet fixture"))
    for invalid in ("1/0", "1/-2", "NaN/1", "1/Infinity", "01/2", "1/02", "-0/1"):
        p = deepcopy(points); p["points"][0]["walletUSDT"] = invalid
        reject(lambda p=p: compare(p=p))
    d = deepcopy(diagnostic); d["usdtBalance"][0]["balance"] = "1000000001/100000000"
    reject(lambda: compare(d))  # API source numeric syntax remains decimal-only.
    pass_case(lambda: require(number(strict_json(b'0.10000000000000001')) == Fraction(10000000000000001, 10**17), "decimal precision"))
    sample = b'{"a":1}'
    pass_case(lambda: checked_raw(sample, hashlib.sha256(sample).hexdigest()))
    reject(lambda: checked_raw(sample, "0"*64))
    for raw in (b'{"a":1,"a":2}', b'{"a":{"b":1,"b":2}}', b'NaN', b'Infinity', b'-Infinity'):
        reject(lambda raw=raw: strict_json(raw))
    for value in (True, "NaN", "Infinity", Decimal("NaN"), 0.1):
        reject(lambda value=value: number(value))
    for key, value in (("ordersSent", True), ("cancelsSent", 1), ("observedAt", True),
                       ("venueTime", 80000), ("status", "FAILED")):
        d = deepcopy(diagnostic); d[key] = value
        reject(lambda d=d: compare(d))
    d = deepcopy(diagnostic); d["observedAt"] = 60000; d["venueTime"] = 60050
    reject(lambda: compare(d))  # Clock screening passes; the exact minute boundary must fail.
    for field, value in (("positionAmt", "-2"), ("positionSide", "LONG"), ("symbol", "MISSINGUSDT")):
        d = deepcopy(diagnostic); d["positions"][0][field] = value
        reject(lambda d=d: compare(d))
    d = deepcopy(diagnostic); d["positions"].append(deepcopy(d["positions"][0]))
    reject(lambda: compare(d))
    d = deepcopy(diagnostic); d["usdtBalance"][0]["balance"] = "10.00000002"
    reject(lambda: compare(d))
    for field, value in (("time", 180000), ("positionCount", 0), ("walletUSDT", "10.1")):
        p = deepcopy(points); p["points"][1][field] = value
        reject(lambda p=p: compare(p=p))
    p = deepcopy(points); p["officialAccountObservation"] = True
    reject(lambda: compare(p=p))
    e = deepcopy(events); e["events"].append({"time": 70000, "kind": "REBATE"})
    reject(lambda: compare(e=e))
    e = deepcopy(events); e["events"][0]["time"] = True
    reject(lambda: compare(e=e))
    native = {**deepcopy(diagnostic), "schema": "disdex-orphan-lock-native-get/v1",
        "status": "SIGNED_FLAT_READONLY_VERIFIED", "capturedAt": 90000, "startedAt": 88000,
        "balances": [{"asset": "USDT", "balance": "10.00000001"}], "positions": [
            {"symbol": "TESTUSDT", "positionSide": side, "positionAmt": "0"} for side in ("BOTH", "LONG", "SHORT")], "openOrders": []}
    flatp = deepcopy(points)
    for row in flatp["points"]:
        row["positionCount"] = 0
    flate = deepcopy(events); flate["events"] = [{"time": 1000, "kind": "REBATE"}]
    pass_case(lambda: compare(native, flatp, flate, True))
    for field, value in (("schema", "wrong"), ("openOrders", [{}]), ("startedAt", True)):
        d = deepcopy(native); d[field] = value
        reject(lambda d=d: compare(d, flatp, flate, True))
    d = deepcopy(native); d["balances"].append(deepcopy(d["balances"][0]))
    reject(lambda: compare(d, flatp, flate, True))
    d = deepcopy(native); d["positions"][0]["positionAmt"] = "1"
    reject(lambda: compare(d, flatp, flate, True))
    log = []
    for index in range(3):
        d = deepcopy(diagnostic); d["observedAt"] += index*1000; d["venueTime"] += index*1000
        log += ["===CHECK_%d_BEGIN===" % (index+1), "1970-01-01T00:01:20Z", json.dumps(d), "RC=0"]
    raw = ("\n".join(log)+"\n").encode()
    pass_case(lambda: require(len(parse_success_log(raw)) == 3, "positive log fixture"))
    reject(lambda: parse_success_log(raw.replace(b"RC=0", b"RC=1", 1)))
    reject(lambda: parse_success_log(raw+b"unexpected\n"))
    failed = b"Error: The service is no longer running: spawn /test/esbuild"
    pass_case(lambda: validate_failed_log(failed))
    reject(lambda: validate_failed_log(failed+b" ASTER_READONLY_ACCOUNT_DIAGNOSTIC_PASS"))
    return count


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path)
    parser.add_argument("--fixture-only", action="store_true")
    args = parser.parse_args()
    result = {"fixtureTestsPassed": selftest()}
    if not args.fixture_only:
        require(args.root is not None, "private root required")
        result["audit"] = audit(args.root)
    print(json.dumps(result, sort_keys=True))

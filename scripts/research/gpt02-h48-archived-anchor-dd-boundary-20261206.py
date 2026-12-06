"""Independently corroborate pinned archived observations; never initialize/reset DD.

Private inputs remain outside the repository. This only reads fixed Git blobs
and saved files, and emits counts, hashes and limitations without account values.
"""
import argparse
import bisect
from collections import defaultdict
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from fractions import Fraction
import hashlib
import json
from pathlib import Path
import subprocess

REPO = Path(__file__).resolve().parents[2]
PEER_COMMIT = "6fb6ac7ee9cfc1340f600b284bd5e3023d23e517"
ARCHIVE_COMMIT = "b984965b7e2ed88a7aeeb8ef8b000203dfaadb99"
ARCHIVE_PATH = "docs/ops/v12-v4-cert-20261009/resume-signed-account.json"
ARCHIVE_BLOB = "334e11db7227e008c63a67f9d0f06b79b6882a19"
ARCHIVE_PIN = "0d04069d6996293e857a4b1b59303a21cb92becef85492f3bb6089058e76d332"
POINTS_PATH = "mtm-1m-review-20261205/private-conditional-1m-mtm.json"
POINTS_PIN = "f29f065a001b66eef45a14317cc7ed30adfde3478c349b4f3681acc21cc579a7"
EVENTS_PATH = "historical-account-anchor-review-20261204/private-relative-account-events.json"
EVENTS_PIN = "e2f61d3d78f417bfe1f0dfc82aa30f9852f41aa49389402f2d0c20d9b5ae3deb"
POSITION_PIN = "46804abf72947800e439ee1a826b48d5e293a0ddfc328d7536b7920d5e80d597"
RUNNERS = ("V4", "Q102", "PENGU", "FET", "IDLE", "HYPE", "V52")


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, "duplicate JSON key")
        result[key] = value
    return result


def decode(raw):
    # Preserve the original decimal token even when the archive uses JSON numbers.
    return json.loads(raw, parse_float=str, object_pairs_hook=unique_object)


def checked(raw, digest):
    require(hashlib.sha256(raw).hexdigest() == digest, "input digest mismatch")
    return decode(raw)


def utc(ms):
    return (datetime(1970, 1, 1, tzinfo=timezone.utc) + timedelta(milliseconds=ms)).isoformat()


def event_scope(replay):
    for flag in ("openingWalletKnown", "openingPositionKnown", "completeExternalFlowWindow", "formalDdAdmissible"):
        require(replay[flag] is False, "conditional evidence authority changed")
    require(replay["notAccountEquity"] is True, "relative events are not equity")
    start, end = replay["start"], replay["endExclusive"]
    require(type(start) is int and type(end) is int and start < end, "event coverage type")
    times = [event["time"] for event in replay["events"]]
    require(times and all(type(t) is int and start <= t < end for t in times), "event coverage")
    require(times == sorted(times), "event order")
    return times


def clock_scope(diagnostic, replay):
    require(diagnostic["status"] == "ASTER_READONLY_ACCOUNT_DIAGNOSTIC_PASS", "diagnostic status")
    for name in ("ordersSent", "cancelsSent", "positionChangesSent"):
        require(type(diagnostic[name]) is int and diagnostic[name] == 0, "mutation counter")
    t, venue = diagnostic["observedAt"], diagnostic["venueTime"]
    require(type(t) is int and type(venue) is int, "clock type")
    lo, hi = sorted((t, venue))
    require(replay["start"] <= lo <= hi < replay["endExclusive"], "clock outside captured coverage")
    require(not any(lo <= event["time"] <= hi for event in replay["events"]), "captured event between clocks")
    return lo, hi


def positions(diagnostic):
    result = {}
    for row in diagnostic["positions"]:
        symbol = row["symbol"]
        require(isinstance(symbol, str) and symbol and symbol not in result, "duplicate or missing symbol")
        require(row["positionSide"] == "BOTH", "position mode not comparable")
        quantity = Fraction(str(row["positionAmt"]))
        require(quantity != 0, "nonzero position summary required")
        result[symbol] = quantity
    return result


def add_fills(initial, rows):
    result = defaultdict(Fraction, initial)
    for row in rows:
        if row["kind"] == "FILL":
            require(isinstance(row["symbol"], str) and row["symbol"], "fill symbol")
            result[row["symbol"]] += Fraction(str(row["signedQuantity"]))
    return {symbol: quantity for symbol, quantity in result.items() if quantity}


def compare_oct09(diagnostic, points, replay):
    event_scope(replay)
    lo, hi = clock_scope(diagnostic, replay)
    require(hi - lo <= 1000, "Oct09 clock gap")
    require(points["formalDdAdmissible"] is False and points["officialAccountObservation"] is False,
            "conditional MTM authority changed")
    require(not positions(diagnostic) and diagnostic["openOrders"] == [], "Oct09 archive is not flat")
    balances = diagnostic["usdtBalance"]
    # This normalized archive labels the balance via the usdtBalance field;
    # it does not retain the raw venue response's asset column.
    require(isinstance(balances, list) and len(balances) == 1, "wallet scope")
    require("asset" not in balances[0] or balances[0]["asset"] == "USDT", "contradictory wallet asset")
    wallet = Fraction(str(balances[0]["balance"]))
    rows = points["points"]
    times = [row["time"] for row in rows]
    require(len(times) >= 2 and all(type(t) is int and t % 60000 == 0 for t in times)
            and all(b - a == 60000 for a, b in zip(times, times[1:])), "minute grid")
    index = bisect.bisect_right(times, diagnostic["observedAt"])
    require(0 < index < len(times), "missing bracket")
    lower, upper = times[index - 1], times[index]
    # Both observation clocks must be strictly inside the audited minute.
    # This rejects the reproduced boundary-crossing false positive upstream.
    require(lower < lo <= hi < upper, "both clocks must be inside the same bracket")
    require(replay["start"] <= lower and upper < replay["endExclusive"], "bracket coverage")
    require(not any(lower <= event["time"] <= upper for event in replay["events"]), "captured event inside bracket")
    for row in rows[index - 1:index + 1]:
        require(Fraction(str(row["walletUSDT"])) == wallet, "wallet mismatch")
        require(type(row["positionCount"]) is int and row["positionCount"] == 0, "conditional positions not flat")
        require(Fraction(str(row["unrealizedUSDT"])) == 0, "unrealized mismatch")
        require(Fraction(str(row["conditionalEquityUSDT"])) == wallet, "conditional equity mismatch")
    prefix = [event for event in replay["events"] if event["time"] < lo]
    require(add_fills({}, prefix) == {}, "conditional prefix quantity mismatch")
    return {"observedAtUtc": utc(diagnostic["observedAt"]), "venueClockDifferenceMs": hi - lo,
            "bothClocksInsideSameMinute": True, "bracketPoints": 2,
            "walletExactMatches": 2, "flatMatches": 2, "zeroUnrealizedMatches": 2,
            "capturedEventsInsideBracket": 0, "conditionalPrefixNonzeroPositions": 0,
            "decimalTokensPreserved": True, "walletCurrencySource": "ARCHIVED_USDT_BALANCE_FIELD"}


def compare_quantity_bridge(first, last, replay):
    event_scope(replay)
    first_lo, first_hi = clock_scope(first, replay)
    last_lo, last_hi = clock_scope(last, replay)
    require(first_hi < last_lo, "archive order")
    opening, observed = positions(first), positions(last)
    require(not opening, "bridge opening archive not flat")
    captured = [event for event in replay["events"] if first_hi < event["time"] < last_lo]
    expected = add_fills(opening, captured)
    require(expected == observed, "between-archive quantity mismatch")
    fills = [event for event in captured if event["kind"] == "FILL"]
    return {"fromObservedAtUtc": utc(first["observedAt"]), "toObservedAtUtc": utc(last["observedAt"]),
            "endingVenueClockDifferenceMs": last_hi - last_lo, "capturedEventsBetweenEitherClockPair": 0,
            "capturedEconomicEvents": len(captured), "capturedFillRows": len(fills),
            "fillSymbols": len({event["symbol"] for event in fills}),
            "openingObservedNonzeroPositions": len(opening), "endingObservedNonzeroPositions": len(observed),
            "exactEndingNonzeroSymbolQuantityMatches": len(expected),
            "usesHistoricalInceptionPositionAssumption": False,
            "endingWalletVerified": False, "costBasisVerified": False, "completeHistoryVerified": False}


def git_raw(commit, path):
    return subprocess.check_output(["git", "-C", str(REPO), "show", commit + ":" + path])


def audit(root, position_archive):
    root, position_archive = root.resolve(), position_archive.resolve()
    require(not root.is_relative_to(REPO) and not position_archive.is_relative_to(REPO), "private input inside repository")
    actual_blob = subprocess.check_output(["git", "-C", str(REPO), "rev-parse", ARCHIVE_COMMIT + ":" + ARCHIVE_PATH], text=True).strip()
    require(actual_blob == ARCHIVE_BLOB, "archive Git blob mismatch")
    outer = checked(git_raw(ARCHIVE_COMMIT, ARCHIVE_PATH), ARCHIVE_PIN)
    require(type(outer["signedDiagnosticExit"]) is int and outer["signedDiagnosticExit"] == 0, "archive diagnostic exit")
    first = decode(outer["signedDiagnostic"])

    def private(relative, pin):
        path = (root / relative).resolve()
        require(path.is_relative_to(root), "private input path escape")
        return checked(path.read_bytes(), pin)

    points = private(POINTS_PATH, POINTS_PIN)
    replay = private(EVENTS_PATH, EVENTS_PIN)
    last = checked(position_archive.read_bytes(), POSITION_PIN)
    require(len(points["points"]) == 109895 and len(replay["events"]) == 470, "pinned input cardinality")
    oct09 = compare_oct09(first, points, replay)
    bridge = compare_quantity_bridge(first, last, replay)
    require(bridge["exactEndingNonzeroSymbolQuantityMatches"] == 2, "pinned ending position cardinality")
    directory = "docs/research/h48-gpt01-official-mtm-20261202/"
    peer_oct09 = decode(git_raw(PEER_COMMIT, directory + "aster-archived-oct09-anchor-review.json"))["audit"]
    peer_oct24 = decode(git_raw(PEER_COMMIT, directory + "aster-archived-prewindow-position-review.json"))["audit"]
    for peer in (peer_oct09, peer_oct24):
        for flag in ("formalDdAdmissible", "ownerCertified", "historicalOpeningStateVerified", "historicalModeVerified", "orderAuthority", "resetAllowed"):
            require(peer[flag] is False, "peer authority changed")
    for key in ("observedAtUtc", "venueClockDifferenceMs", "walletExactMatches", "flatMatches", "zeroUnrealizedMatches"):
        require(oct09[key] == peer_oct09["comparison"][key], "peer Oct09 result mismatch")
    require(bridge["toObservedAtUtc"] == peer_oct24["positionComparison"]["observedAtUtc"]
            and bridge["endingVenueClockDifferenceMs"] == peer_oct24["positionComparison"]["venueClockDifferenceMs"], "peer Oct24 clock mismatch")
    return {"schema": "h48-gpt02-archived-anchor-dd-boundary/v1", "peerSourceCommit": PEER_COMMIT,
            "classification": "ARCHIVED_OBSERVATION_CORROBORATION_ONLY",
            "inputs": {"oct09Commit": ARCHIVE_COMMIT, "oct09Path": ARCHIVE_PATH, "oct09GitBlob": ARCHIVE_BLOB,
                       "oct09Sha256": ARCHIVE_PIN, "conditionalMtmSha256": POINTS_PIN,
                       "relativeEventsSha256": EVENTS_PIN, "oct24PositionSha256": POSITION_PIN},
            "conditionalMinutePoints": len(points["points"]), "capturedEconomicEvents": len(replay["events"]),
            "oct09": oct09, "betweenArchivedSnapshots": bridge,
            "formalRunnerCumulativeMtm": {runner: None for runner in RUNNERS},
            "formalDdAdmissible": False, "ddCalculated": False, "historicalOpeningStateVerified": False,
            "historicalModeVerified": False, "ownerCertified": False, "financialInheritanceVerified": False,
            "newDdInitializationAnchorAdmissible": False, "resetAllowed": False, "orderAuthority": False,
            "limitations": [
                "Both observations are archived normalized diagnostics, not retained raw signed API pages or independent account identity proof.",
                "The quantity bridge starts at the archived flat snapshot; it does not require a zero-position assumption at historical inception.",
                "Matching endpoint quantities cannot prove absent missing round trips, complete cash flows, cost basis, historical position mode or continuous mark-to-market.",
                "The Oct24 position-only observation cannot verify an ending wallet balance or non-USDT valuation.",
                "No Runner ownership, old financial-state inheritance, cumulative peak/DD or reset authority is established."]}


def selftest():
    first = {"status": "ASTER_READONLY_ACCOUNT_DIAGNOSTIC_PASS", "observedAt": 90000, "venueTime": 89950,
             "ordersSent": 0, "cancelsSent": 0, "positionChangesSent": 0, "positions": [], "openOrders": [],
             "usdtBalance": [{"balance": "10.000000000000000001"}]}
    last = {**deepcopy(first), "observedAt": 300000, "venueTime": 299950,
            "positions": [{"symbol": "XUSDT", "positionSide": "BOTH", "positionAmt": "2"}]}
    points = {"formalDdAdmissible": False, "officialAccountObservation": False, "points": [
        {"time": t, "walletUSDT": "10.000000000000000001", "unrealizedUSDT": "0", "positionCount": 0,
         "conditionalEquityUSDT": "10.000000000000000001"} for t in (60000, 120000)]}
    replay = {"start": 0, "endExclusive": 600000, "openingWalletKnown": False, "openingPositionKnown": False,
              "completeExternalFlowWindow": False, "formalDdAdmissible": False, "notAccountEquity": True,
              "events": [{"time": 1000, "kind": "FUNDING"},
                         {"time": 180000, "kind": "FILL", "symbol": "XUSDT", "signedQuantity": "2"},
                         {"time": 420000, "kind": "FILL", "symbol": "XUSDT", "signedQuantity": "-2"}]}
    require(compare_oct09(first, points, replay)["walletExactMatches"] == 2, "positive wallet fixture")
    require(compare_quantity_bridge(first, last, replay)["exactEndingNonzeroSymbolQuantityMatches"] == 1, "positive bridge fixture")
    require(decode('{"value":10.000000000000000001}')["value"] == "10.000000000000000001", "decimal token fixture")
    count = 3
    prehistory = deepcopy(replay)
    prehistory["events"][0] = {"time": 1000, "kind": "FILL", "symbol": "PREHISTORYUSDT", "signedQuantity": "7"}
    require(compare_quantity_bridge(first, last, prehistory) == compare_quantity_bridge(first, last, replay),
            "quantity bridge must not assume historical inception positions")
    count += 1

    def reject(action):
        nonlocal count
        try:
            action()
        except ValueError:
            count += 1
        else:
            raise ValueError("negative fixture accepted")

    crossing = deepcopy(first)
    crossing.update(observedAt=60010, venueTime=59950)
    crossing_events = deepcopy(replay)
    crossing_events["events"][0]["time"] = 59980
    reject(lambda: compare_oct09(crossing, points, crossing_events))
    reject(lambda: compare_oct09(crossing, points, replay))
    contradictory = deepcopy(first)
    contradictory["usdtBalance"][0]["asset"] = "OTHER"
    reject(lambda: compare_oct09(contradictory, points, replay))
    for key, value in (("walletUSDT", "10"), ("positionCount", 1), ("unrealizedUSDT", "1"),
                       ("conditionalEquityUSDT", "11"), ("time", 180000)):
        changed = deepcopy(points)
        changed["points"][1][key] = value
        reject(lambda: compare_oct09(first, changed, replay))
    changed = deepcopy(points)
    changed["officialAccountObservation"] = True
    reject(lambda: compare_oct09(first, changed, replay))
    for key, value in (("ordersSent", True), ("positions", []), ("venueTime", 179999)):
        changed = deepcopy(last)
        changed[key] = value
        reject(lambda: compare_quantity_bridge(first, changed, replay))
    changed = deepcopy(last)
    changed["positions"][0]["positionSide"] = "LONG"
    reject(lambda: compare_quantity_bridge(first, changed, replay))
    changed = deepcopy(replay)
    changed["events"] = [changed["events"][0], changed["events"][2]]
    reject(lambda: compare_quantity_bridge(first, last, changed))
    changed = deepcopy(replay)
    changed["formalDdAdmissible"] = True
    reject(lambda: compare_quantity_bridge(first, last, changed))
    reject(lambda: checked(b"[]", "0" * 64))
    reject(lambda: decode('{"same":1,"same":2}'))
    return count


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path)
    parser.add_argument("--position-archive", type=Path)
    parser.add_argument("--fixture-only", action="store_true")
    args = parser.parse_args()
    result = {"fixtureTestsPassed": selftest()}
    if not args.fixture_only:
        require(args.root is not None and args.position_archive is not None, "explicit private paths required")
        result["audit"] = audit(args.root, args.position_archive)
    print(json.dumps(result, indent=2, sort_keys=True))

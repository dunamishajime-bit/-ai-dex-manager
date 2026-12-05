"""Audit a historical operator close receipt. No venue calls or trading authority."""
import argparse
import hashlib
import json
import sys
from decimal import Decimal
from pathlib import Path
from datetime import datetime, timezone

RECEIPT_SHA = "4388688f93277b28872e17c65b3d912204bffdf44448c255eb849597ff7a723c"
def read(path, digest):
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != digest:
        raise ValueError("evidence SHA mismatch: " + path.name)
    return json.loads(raw)

def require(condition, message):
    if not condition:
        raise ValueError(message)

def dec(v):
    return Decimal(str(v))

def audit(root, raw):
    require(hashlib.sha256(raw).hexdigest() == RECEIPT_SHA, "receipt SHA")
    j = json.loads(raw)
    r = root / "aster-orders-recapture-20261204"
    x = read(r / "reverse-entry-manual-review/private-review.json",
             "fc29b40b79fb62dc2cde6d7d3e08816f060739203525e43a834b73335837f1b9")
    om = read(r / "recapture-manifest.json",
              "765304b04902e17eddf098f98f03dc5dc2b2ebea6cd4515067b61f9c90441732")
    orders = {}
    for page in om["pages"]:
        for o in read(r / page["file"], page["sha256"]):
            k = o["symbol"], str(o["orderId"])
            require(k not in orders, "duplicate order")
            orders[k] = o
    m = read(root / "aster-joined-recapture-20261204/linked-raw-manifest.json",
             "477e1c4d0606bd1fd03f4c10f178952bc824d820306dced0b84f0aecb4defb32")
    trades = {}
    for page in m["responses"]:
        if page["kind"] != "userTrades":
            continue
        for t in read(root / page["path"], page["sha256"]):
            k = t["symbol"], str(t["id"])
            require(k not in trades, "duplicate trade")
            trades[k] = t
    require(len(orders) == 306 and len(trades) == 193, "source coverage")
    o = j["order"]
    key = o["symbol"], str(o["orderId"])
    actual = orders[key]
    exact = ("symbol", "orderId", "clientOrderId", "side", "positionSide",
             "reduceOnly", "type", "origType", "status", "time", "updateTime")
    numeric = ("origQty", "executedQty", "cumQuote", "avgPrice")
    require(all(o[k] == actual[k] for k in exact), "order identity")
    require(all(dec(o[k]) == dec(actual[k]) for k in numeric), "order numeric")
    ts = [t for t in trades.values() if (t["symbol"], str(t["orderId"])) == key]
    require(len(ts) == 1, "single official fill")
    t = ts[0]
    matches = [v for v in x["unassignedRoundTrips"] if v["symbol"] == key[0]
               and str(v["exitOrderId"]) == key[1]]
    require(len(matches) == 1, "unassigned round-trip exit")
    require(str(t["id"]) in [str(v) for v in matches[0]["exitTradeIds"]], "fill lineage")
    f = j["fill"]
    require(f["symbol"] == t["symbol"] and f["side"] == t["side"], "fill side/symbol")
    require(str(f["order_id"]) == key[1] and f["client_id"] == o["clientOrderId"]
            and j["clientId"] == o["clientOrderId"], "receipt execution identity")
    require(dec(f["executed_qty"]) == dec(t["qty"]) == dec(o["executedQty"])
            and dec(f["average_price"]) == dec(t["price"]), "fill quantity/price")
    require(o["side"] == "BUY" and o["reduceOnly"] is True
            and o["positionSide"] == "BOTH" and o["status"] == "FILLED", "close shape")
    require(len(j["before"]) == len(j["after"]) == 1, "position rows")
    b, a = j["before"][0], j["after"][0]
    require(b["symbol"] == a["symbol"] == t["symbol"]
            and b["positionSide"] == a["positionSide"] == "BOTH", "position identity")
    require(dec(b["positionAmt"]) < 0 and dec(a["positionAmt"]) == 0
            and -dec(b["positionAmt"]) == dec(t["qty"]), "position close")
    require(j["flat"] is True and j["status"] == "verified-flat"
            and j["openOrdersAfter"] == [], "receipt final state")
    require(isinstance(j["userInstruction"], str) and bool(j["userInstruction"].strip()),
            "recorded operator instruction")
    return {
        "schema": "h48-gpt03-operator-close-origin-review/v1",
        "receiptSha256": RECEIPT_SHA,
        "sourceOrders": len(orders), "sourceFills": len(trades),
        "orderFieldsExact": len(exact) + len(numeric),
        "receiptExecutionIdentityQuantityPriceExact": True,
        "recordedUserInstructionPresent": True,
        "beforeAfterPositionIdentityAndQuantityExact": True,
        "archiveReportsVerifiedFlatAndNoOpenOrders": True,
        "matchedUnassignedRoundTripExits": 1,
        "matchedSymbol": t["symbol"],
        "officialFillTimeUtc": datetime.fromtimestamp(t["time"]/1000, timezone.utc).isoformat(),
        "executionOriginEvidence": "ARCHIVED_OPERATOR_CLOSE",
        "positionOwnerCertified": False,
        "entryOriginVerified": False,
        "ownerCertified": False, "formalDdAdmissible": False, "orderAuthority": False,
        "limitations": ["Archived operator execution evidence, not independent formal owner attestation",
                        "Only exit execution origin supported; opening owner and DD allocation remain unknown",
                        "No historical position-mode continuity inferred from one BOTH observation"]
    }

if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--root", type=Path, required=True)
    args = p.parse_args()
    print(json.dumps(audit(args.root.resolve(), sys.stdin.buffer.read()), sort_keys=True))

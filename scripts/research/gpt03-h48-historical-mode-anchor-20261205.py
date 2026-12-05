"""Offline validation of two recovered historical account audit summaries.
These are transformed summaries, not authenticated raw venue responses.
"""
import argparse
import hashlib
import json
import subprocess
from datetime import datetime
from decimal import Decimal
from pathlib import Path

RECORDS = [
    ("history-23ddd4b01fcff38cd10d4d4614221f93dc6b44e5.json",
     "3d52163b451ac73f697915a9631fd3d99a110e5f3ac602c46401d59cca9ce0e4"),
    ("history-23ddd4b01fcff38cd10d4d4614221f93dc6b44e5-postcutover.json",
     "faeaf13ede4d841b12ce5de5cb944b2a000f9f8601654474c1adfb72d9e3a807"),
]
RELEASE = "23ddd4b01fcff38cd10d4d4614221f93dc6b44e5"
CANONICAL = (
    "const fs=require('node:fs'),crypto=require('node:crypto');"
    "const x=JSON.parse(fs.readFileSync(0,'utf8'));"
    "const {evidenceSha256,...payload}=x;"
    "const actual=crypto.createHash('sha256').update(JSON.stringify(payload)).digest('hex');"
    "if(actual!==evidenceSha256)process.exit(2);process.stdout.write(actual);"
)

def require(condition, reason):
    if not condition:
        raise ValueError(reason)

def audit(root):
    results, balances, times = [], [], []
    for name, expected in RECORDS:
        raw = (root / name).read_bytes()
        require(hashlib.sha256(raw).hexdigest() == expected, "original byte digest")
        inner = subprocess.run(["node", "-e", CANONICAL], input=raw,
                               capture_output=True, check=True).stdout.decode()
        j = json.loads(raw, parse_float=Decimal)
        require(j["evidenceSha256"] == inner, "internal digest")
        require(j["schema"] == "disdex-v12-v4-production-history-readonly-audit/v1"
                and j["status"] == "PASS_SIGNED_GET_ONLY"
                and j["deployedRelease"] == RELEASE
                and j["productionHost"] is True
                and j["mutationCalls"] == 0 and j["secretDisclosed"] is False,
                "archive identity")
        require(j["positionMode"]["dualSidePosition"] is False, "reported mode")
        a = j["accountSummary"]
        require(a["nonzeroPositionCount"] == 0 and a["openOrderCount"] == 0
                and j["nonzeroPositions"] == [] and j["openOrders"] == [],
                "reported flat")
        b = Decimal(str(a["usdtBalance"]))
        require(b.is_finite() and b > 0, "positive reported wallet")
        balances.append(b)
        times.append(datetime.fromisoformat(j["observedAt"].replace("Z", "+00:00")))
        results.append({
            "name": name, "sha256": expected, "evidenceSha256": inner,
            "observedAt": j["observedAt"], "deployedRelease": RELEASE,
            "reportedDualSidePosition": False,
            "reportedNonzeroPositions": 0, "reportedOpenOrders": 0,
            "reportedWalletPositive": True,
            "summaryTradeCount": j["tradeHistory"]["totalTrades"],
            "summaryQueriedSymbols": j["tradeHistory"]["queriedSymbols"],
        })
    require(times[0] < times[1], "observation order")
    return {
        "schema": "h48-gpt03-historical-mode-anchor-review/v1",
        "records": results, "byteAndInternalDigestChecks": 2,
        "reportedWalletEqualAcrossObservations": balances[0] == balances[1],
        "observationGapMilliseconds": int((times[1] - times[0]).total_seconds()*1000),
        "rawVenuePositionModeResponseRecovered": False,
        "historicalModeVerified": False,
        "historicalOpeningStateVerified": False,
        "officialAccountObservation": False,
        "formalDdAdmissible": False, "ownerCertified": False, "orderAuthority": False,
        "limitations": [
            "Archive reports two point-in-time audits, not historical continuity.",
            "Producer maps mode?.dualSidePosition===true; missing or nonboolean value can become false.",
            "Producer converts invalid numeric values to zero and filters position quantities below 1e-12.",
            "Reported observedAt is generated after multiple calls and historical trade scans, not exact API acquisition time.",
            "Raw signed API responses and historical on-disk release are unavailable in inspected paths.",
            "Use original reports for independent diagnostic wallet/position reconciliation; not a formal DD input."
        ]
    }

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, required=True)
    print(json.dumps(audit(parser.parse_args().root.resolve()), sort_keys=True))

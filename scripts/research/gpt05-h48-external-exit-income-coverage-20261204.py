"""Pinned external-exit candidate Income coverage. Local private inputs only.
No formal attribution, monetary allocation, historical balance or DD inference.
"""
import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
import runpy
import subprocess

h = runpy.run_path(str(Path(__file__).with_name("gpt02-h48-order-notification-audit-20261204.py")))
require, read, ident, parse = (h[k] for k in ("require", "read", "ident", "parse"))
PIN = "9e7b476c2b035a57728409a02c610cf76ac3a200"


def audit(root):
    root = root.resolve()
    require(not root.is_relative_to(Path(__file__).resolve().parents[2]), "private source inside repository")
    j = parse(subprocess.check_output(["git", "show", PIN + ":docs/research/h48-gpt01-official-mtm-20261202/aster-external-exit-review.json"]))
    require(j["formalDdAdmissible"] is False and j["ownerCertified"] is False, "unexpected authority")
    r = root / "aster-orders-recapture-20261204" / "external-exit-review"
    a = read(r, "aggregate-expanded-review.json", j["expandedReviewSha256"])
    require(a == j["expandedReview"], "aggregate mismatch")
    p = read(r, "private-expanded-review.json", a["privateEvidenceSha256"])
    require(p["formalDdAdmissible"] is False, "unexpected authority")
    owners = {(x["symbol"], ident(x["orderId"])): x["candidateOwner"] for x in p["owners"]}
    fund = {ident(x["transactionId"]) for x in p["fundingCandidates"]}
    require(len(owners) == len(p["owners"]) == 149 and len(fund) == len(p["fundingCandidates"]) == 113, "candidate conflict")
    m = read(root, "aster-joined-recapture-20261204/linked-raw-manifest.json", "477e1c4d0606bd1fd03f4c10f178952bc824d820306dced0b84f0aecb4defb32")
    trades = {}; income = []
    for f in m["responses"]:
        for t in read(root, f["path"], f["sha256"]):
            if f["kind"] == "userTrades":
                k = (t["symbol"], ident(t["id"]))
                require(k not in trades, "duplicate fill")
                trades[k] = (k[0], ident(t["orderId"]))
            else:
                require(f["kind"] == "income", "unexpected response")
                income.append(t)
    require(len(trades) == 193 and len(income) == 560 and set(owners) <= set(trades.values()) and sum(k in owners for k in trades.values()) == 176, "source coverage")
    counts = defaultdict(Counter); seen = set(); funding_ids = set()
    for t in income:
        typ = t["incomeType"]; i = ident(t["tranId"])
        require((typ, i) not in seen, "duplicate Income"); seen.add((typ, i))
        if typ in ("COMMISSION", "REALIZED_PNL"):
            k = (t["symbol"], ident(t["tradeId"]))
            require(k in trades, "missing trade")
            bucket = "candidate" if trades[k] in owners else "unresolved"
        elif typ == "FUNDING_FEE":
            funding_ids.add(i)
            bucket = "candidate" if i in fund else "unresolved"
        else:
            require(typ == "APOLLOX_DEX_REBATE_RECOMMENDED", "unexpected Income type")
            bucket = "not_allocated"
        counts[typ][bucket] += 1
    require(fund <= funding_ids and len(funding_ids) == 145 and sum(sum(x.values()) for x in counts.values()) == 560, "Income coverage")
    return {"incomeCoverage": dict(counts), "candidateFills": 176, "formalDdAdmissible": False, "ownerAttested": 0, "ddCalculated": False}


if __name__ == "__main__":
    a = argparse.ArgumentParser()
    a.add_argument("--root", type=Path, required=True)
    print(json.dumps(audit(a.parse_args().root), sort_keys=True))

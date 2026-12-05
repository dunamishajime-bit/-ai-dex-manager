"""Offline timing audit. Never certify owner, venue posting semantics, or DD."""
import argparse
import hashlib
import json
from collections import Counter, defaultdict
from fractions import Fraction as F
from pathlib import Path


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def read(root, name, pin):
    raw = (root / name).read_bytes()
    require(hashlib.sha256(raw).hexdigest() == pin, "source digest")
    return json.loads(raw)


def unique(rows, key):
    result = {key(x): x for x in rows}
    require(len(result) == len(rows), "duplicate identity")
    return result


def compare(a, b, times):
    keys = sorted(set(a) | set(b))
    i = n = different = 0
    delta = F(0)
    for t in times:
        while i < len(keys) and keys[i] < t:
            k = keys[i]
            delta += b.get(k, F(0)) - a.get(k, F(0))
            i += 1
        n += 1
        different += bool(delta)
    return {"points": n, "different": different, "exact": n-different}


def audit(root):
    require(not root.resolve().is_relative_to(Path(__file__).resolve().parents[2]), "private root inside repo")
    ev = read(root, "historical-account-anchor-review-20261204/private-relative-account-events.json", "e2f61d3d78f417bfe1f0dfc82aa30f9852f41aa49389402f2d0c20d9b5ae3deb")["events"]
    m = read(root, "official-window-coverage-review-20261205/income-page-manifest.json", "14e8a1aea6325202f730e9b4e81f77b5992fc17c54ca17da7708ce49b8625023")
    pages = [p for p in m["pages"] if p["kind"] == "income-window"]
    require(len(pages) == 1, "income page identity")
    p = pages[0]
    inc = read(root, "official-window-coverage-review-20261205/"+p["file"], p["sha256"])["rows"]
    require(len(ev) == 470 and len(inc) == 560, "row count")
    unique(inc, lambda x: (x["incomeType"], str(x["tranId"])))
    unique(ev, lambda x: (x["kind"], x["symbol"], str(x["id"])))
    fills = unique([x for x in ev if x["kind"] == "FILL"], lambda x: (x["symbol"], str(x["id"])))
    other = unique([x for x in ev if x["kind"] != "FILL"], lambda x: (x["kind"], str(x["id"])))
    a, b, linked = defaultdict(F), defaultdict(F), defaultdict(F)
    c = Counter()
    maximum = 0
    for x in ev:
        a[x["time"]] += F(x["walletDelta"])
    for x in inc:
        require(x["asset"] == "USDT", "asset")
        typ = x["incomeType"]
        amount = F(str(x["income"]))
        t = x["time"]
        b[t] += amount
        if typ in ("COMMISSION", "REALIZED_PNL"):
            e = fills[x["symbol"], str(x["tradeId"])]
            c["directRows"] += 1
            c["floorSecond"] += t == e["time"] // 1000 * 1000
        else:
            kind = {"FUNDING_FEE":"FUNDING", "APOLLOX_DEX_REBATE_RECOMMENDED":"REBATE"}[typ]
            e = other[kind, str(x["tranId"])]
            require(t == e["time"], "non-fill clock")
        linked[e["kind"], e["symbol"], str(e["id"])] += amount
        delta = e["time"]-t
        c["earlier"] += delta > 0
        c["later"] += delta < 0
        maximum = max(maximum, abs(delta))
    for e in ev:
        require(linked[e["kind"],e["symbol"],str(e["id"])] == F(e["walletDelta"]), "per-event cash")
    require(sum(a.values()) == sum(b.values()), "cash conservation")
    require(c["directRows"] == c["floorSecond"] == 283 and c["earlier"] == 279 and not c["later"] and maximum == 950, "observed clock pattern")
    grids = {name:compare(a,b,range(1789257600000,1795851274918,step)) for name,step in (("1m",60000),("5m",300000),("1h",3600000))}
    require(all(not v["different"] for v in grids.values()), "boundary cash difference")
    return {"directIncomeRows":283,"floorSecondRows":283,"earlierRows":279,"maximumDifferenceMs":maximum,"grids":grids,"formalDdAdmissible":False,"officialAccountObservation":False}


def selftest():
    require(compare({1000:F(1)},{999:F(1)},[999,1000,1001]) == {"points":3,"different":1,"exact":2}, "strict boundary test")
    require(compare({1000:F(1)},{999:F(1)},[0,2000]) == {"points":2,"different":0,"exact":2}, "resolved timing test")
    try:
        unique([{"x":1},{"x":1}],lambda x:x["x"])
    except ValueError:
        pass
    else:
        raise ValueError("duplicate rejection test")
    return 3


if __name__ == "__main__":
    p=argparse.ArgumentParser();p.add_argument("--root",type=Path,required=True);args=p.parse_args()
    print(json.dumps({"syntheticTestsPassed":selftest(),"audit":audit(args.root)},sort_keys=True))

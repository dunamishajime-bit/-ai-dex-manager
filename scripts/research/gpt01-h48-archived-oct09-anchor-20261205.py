"""Review archived signed-diagnostic summary against conditional MTM, never certify DD."""
import argparse, bisect, hashlib, json, subprocess
from datetime import datetime, timezone
from fractions import Fraction
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
COMMIT = "b984965b7e2ed88a7aeeb8ef8b000203dfaadb99"
SOURCE = "docs/ops/v12-v4-cert-20261009/resume-signed-account.json"
BLOB = "334e11db7227e008c63a67f9d0f06b79b6882a19"
SOURCE_SHA256 = "0d04069d6996293e857a4b1b59303a21cb92becef85492f3bb6089058e76d332"
POINTS = "mtm-1m-review-20261205/private-conditional-1m-mtm.json"
POINTS_PIN = "f29f065a001b66eef45a14317cc7ed30adfde3478c349b4f3681acc21cc579a7"
EVENTS = "historical-account-anchor-review-20261204/private-relative-account-events.json"
EVENTS_PIN = "e2f61d3d78f417bfe1f0dfc82aa30f9852f41aa49389402f2d0c20d9b5ae3deb"

def require(ok, message):
    if not ok:
        raise ValueError(message)

def checked_json(raw, pin):
    require(hashlib.sha256(raw).hexdigest() == pin, "digest mismatch")
    return json.loads(raw)

def compare(d, p, e):
    require(d["status"] == "ASTER_READONLY_ACCOUNT_DIAGNOSTIC_PASS", "diagnostic status")
    require(all(type(d[k]) is int and d[k] == 0 for k in ("ordersSent","cancelsSent","positionChangesSent")), "mutation counters")
    require(d["positions"] == [] and d["openOrders"] == [], "anchor not flat")
    require(isinstance(d["usdtBalance"], list) and len(d["usdtBalance"]) == 1, "wallet scope")
    require(p["formalDdAdmissible"] is False and p["officialAccountObservation"] is False and e["formalDdAdmissible"] is False, "authority promotion")
    t = d["observedAt"]
    require(type(t) is int and type(d["venueTime"]) is int and abs(t-d["venueTime"]) <= 1000, "clock mismatch")
    pts = p["points"]
    times = [v["time"] for v in pts]
    require(len(times) >= 2 and all(type(x) is int and x % 60000 == 0 for x in times) and all(b-a == 60000 for a,b in zip(times,times[1:])), "minute grid")
    i = bisect.bisect_right(times,t)
    require(0 < i < len(times) and times[i-1] < t < times[i], "no strict bracket")
    lo, hi = sorted((t, d["venueTime"]))
    require(times[i-1] < lo <= hi < times[i], "both clocks must be inside the same bracket")
    require(e["start"] <= times[i-1] and times[i] < e["endExclusive"], "event coverage")
    events = [v["time"] for v in e["events"]]
    require(events and all(type(v) is int and e["start"] <= v < e["endExclusive"] for v in events), "event scope")
    require(not any(times[i-1] <= v <= times[i] for v in events), "intervening event")
    wallet = Fraction(str(d["usdtBalance"][0]["balance"]))
    for v in pts[i-1:i+1]:
        require(Fraction(str(v["walletUSDT"])) == wallet, "wallet disagreement")
        require(type(v["positionCount"]) is int and v["positionCount"] == 0 and Fraction(str(v["unrealizedUSDT"])) == 0, "position disagreement")
        require(Fraction(str(v["conditionalEquityUSDT"])) == wallet, "equity disagreement")
    return {"observedAtUtc":datetime.fromtimestamp(t/1000,timezone.utc).isoformat(),
            "venueClockDifferenceMs":abs(t-d["venueTime"]), "bracketPoints":2,
            "walletExactMatches":2,"flatMatches":2,"zeroUnrealizedMatches":2,
            "interveningCapturedEvents":0,"nearestCapturedEventDistanceMs":min(abs(v-t) for v in events)}

def audit(root):
    root = root.resolve()
    require(not root.is_relative_to(REPO), "private evidence inside repository")
    ref = COMMIT+":"+SOURCE
    blob = subprocess.check_output(["git","-C",str(REPO),"rev-parse",ref],text=True).strip()
    require(blob == BLOB, "Git blob mismatch")
    outer = checked_json(subprocess.check_output(["git","-C",str(REPO),"cat-file","blob",blob]), SOURCE_SHA256)
    require(type(outer["signedDiagnosticExit"]) is int and outer["signedDiagnosticExit"] == 0, "diagnostic exit")
    def read(rel,pin):
        path=(root/rel).resolve()
        require(path.is_relative_to(root),"path escape")
        return checked_json(path.read_bytes(),pin)
    p=read(POINTS,POINTS_PIN); e=read(EVENTS,EVENTS_PIN)
    require(len(p["points"])==109895 and len(e["events"])==470,"pinned cardinality")
    result=compare(json.loads(outer["signedDiagnostic"]),p,e)
    return {"schema":"h48-gpt01-archived-oct09-anchor/v1","sourceCommit":COMMIT,
            "sourcePath":SOURCE,"sourceGitBlob":BLOB,"sourceSha256":SOURCE_SHA256,
            "conditionalMtmSha256":POINTS_PIN,"relativeEventsSha256":EVENTS_PIN,
            "classification":"ARCHIVED_NORMALIZED_SIGNED_DIAGNOSTIC_SUMMARY_CORROBORATION_ONLY",
            "comparison":result,"formalDdAdmissible":False,"ownerCertified":False,
            "historicalOpeningStateVerified":False,"historicalModeVerified":False,
            "officialAccountObservation":False,"orderAuthority":False,"resetAllowed":False,
            "limitations":["Archived normalized summary, not stored raw signed API pages",
            "Only one historical timestamp and conditional USDT replay; does not establish inception, complete history, non-USDT value or continuous observation",
            "No historical ownership, financial inheritance, formal DD or order authorization"]}

def selftest():
    from copy import deepcopy
    d={"status":"ASTER_READONLY_ACCOUNT_DIAGNOSTIC_PASS","observedAt":90000,"venueTime":89950,
       "positions":[],"openOrders":[],"usdtBalance":[{"balance":"10"}],
       "ordersSent":0,"cancelsSent":0,"positionChangesSent":0}
    p={"formalDdAdmissible":False,"officialAccountObservation":False,"points":[
        {"time":t,"walletUSDT":"10","unrealizedUSDT":"0","positionCount":0,"conditionalEquityUSDT":"10"} for t in (60000,120000)]}
    e={"formalDdAdmissible":False,"start":0,"endExclusive":180001,"events":[{"time":1000}]}
    require(compare(d,p,e)["walletExactMatches"]==2,"positive fixture")
    count=1
    def reject(a,b,c):
        nonlocal count
        try: compare(a,b,c)
        except ValueError: count+=1
        else: raise ValueError("negative fixture accepted")
    for key,value in [("ordersSent",1),("positions",[{}]),("openOrders",[{}]),("venueTime",1000),("observedAt",60000)]:
        a=deepcopy(d);a[key]=value;reject(a,p,e)
    # Both sampling clocks must stay inside one strict minute bracket.
    for observed,venue,event in [(60010,59950,59980),(60010,59950,1000),
                                 (119990,120010,120005),(119990,120010,1000),
                                 (60010,60000,1000),(119990,120000,1000)]:
        a=deepcopy(d);a["observedAt"]=observed;a["venueTime"]=venue
        c=deepcopy(e);c["events"]=[{"time":event}];reject(a,p,c)
    for key,value in [("walletUSDT","10.01"),("positionCount",1),("unrealizedUSDT","1"),("conditionalEquityUSDT","11"),("time",180000)]:
        b=deepcopy(p);b["points"][1][key]=value;reject(d,b,e)
    b=deepcopy(p);b["officialAccountObservation"]=True;reject(d,b,e)
    c=deepcopy(e);c["events"].append({"time":90000});reject(d,p,c)
    c=deepcopy(e);c["endExclusive"]=100000;reject(d,p,c)
    try: checked_json(b"[]","0"*64)
    except ValueError: count+=1
    else: raise ValueError("bad hash accepted")
    return count

if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--root",type=Path)
    parser.add_argument("--fixture-only",action="store_true")
    args=parser.parse_args()
    out={"fixtureTestsPassed":selftest()}
    if not args.fixture_only:
        require(args.root is not None,"private root required")
        out["audit"]=audit(args.root)
    print(json.dumps(out,sort_keys=True))

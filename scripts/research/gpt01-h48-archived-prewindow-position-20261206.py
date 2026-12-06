"""Offline corroboration of archived fills and position-only snapshot; no DD authority."""
import argparse, collections, datetime, hashlib, json, subprocess
from fractions import Fraction as F
from pathlib import Path

REPO=Path(__file__).resolve().parents[2]
HISTORY_PATH="data/trade-history-git.json"
BSC=("5ba0a7717ee0ea0ddde8914a9489c3b16d80f15e","e7fc15a770949f09cbafe14fd96120ef7c7afd81","a279530e56830f613613a2b9746ea5b8067a34046af875dedc6c9159360cdacd")
ASTER=("ef6b3f8f80cb0f70bf7015efac66627c14998cbf","a46fb4295ee4c1ec5ac017fe2e76319c08888026","964baa833a6ef8626db7163f4c4b877175935047a653ef2cf848460d2dfc6880")
DUPLICATE=("7f66c3c36b4e556b8d98a6c0739330d5a7ef3f63",ASTER[1],ASTER[2])
MANIFEST_PIN="d21443d559727caad7047b67d8fb5d314c9254dcf27d65b6b81cb7f3d959cd7b"
EVENT_PIN="e2f61d3d78f417bfe1f0dfc82aa30f9852f41aa49389402f2d0c20d9b5ae3deb"
POSITION_PIN="46804abf72947800e439ee1a826b48d5e293a0ddfc328d7536b7920d5e80d597"

def require(ok,msg):
    if not ok: raise ValueError(msg)

def checked(raw,pin):
    require(hashlib.sha256(raw).hexdigest()==pin,"digest mismatch")
    return json.loads(raw,parse_float=str)

def source(pin):
    commit,blob,digest=pin
    actual=subprocess.check_output(["git","-C",str(REPO),"rev-parse",commit+":"+HISTORY_PATH],text=True).strip()
    require(actual==blob,"Git blob mismatch")
    return checked(subprocess.check_output(["git","-C",str(REPO),"cat-file","blob",blob]),digest)

def utc(ms):
    return datetime.datetime.fromtimestamp(ms/1000,datetime.timezone.utc).isoformat()

def milliseconds(t):
    d=datetime.datetime.fromisoformat(t.replace("Z","+00:00"))
    require(d.tzinfo is not None,"naive time")
    return (d-datetime.datetime(1970,1,1,tzinfo=datetime.timezone.utc))//datetime.timedelta(milliseconds=1)

def fill_key(x):
    return (x["symbol"],str(x["id"]),str(x["orderId"]))

def compare_fills(archived,official):
    idx={}
    for x in official:
        k=fill_key(x);require(k not in idx,"duplicate official identity");idx[k]=x
    out=collections.Counter();seen=set()
    for a in archived:
        require(a["provider"]=="AsterDex" and a["action"] in ("BUY","SELL"),"archive venue or side")
        buy=a["action"]=="BUY"
        require((a["sourceSymbol"] if buy else a["destSymbol"])=="USDT","archive asset scope")
        k=((a["destSymbol"] if buy else a["sourceSymbol"])+"USDT",str(a["tradeId"]),str(a["orderId"]))
        require(k not in seen,"duplicate archive identity");seen.add(k)
        require(k in idx,"missing official identity");b=idx[k]
        out["identity"]+=1
        checks={"time":milliseconds(a["executedAt"])==b["time"],"side":a["action"]==b["side"],
          "quantity":F(str(a["destAmount"] if buy else a["sourceAmount"]))==F(str(b["qty"])),
          "commission":F(str(a["commission"]))==F(str(b["commission"])),
          "commissionAsset":a["commissionAsset"]==b["commissionAsset"],
          "maker":type(a["maker"]) is bool and a["maker"]==b["maker"]}
        for name,ok in checks.items():
            require(ok,"fill disagreement: "+name);out[name]+=1
        if a.get("realizedPnlUsd") is not None:
            require(F(str(a["realizedPnlUsd"]))==F(str(b["realizedPnl"])),"PnL disagreement")
            out["realizedPnlComparable"]+=1;out["realizedPnlExact"]+=1
        else: out["realizedPnlAbsent"]+=1
    return dict(out)

def compare_positions(anchor,replay):
    require(anchor["status"]=="ASTER_READONLY_ACCOUNT_DIAGNOSTIC_PASS","diagnostic status")
    require(all(type(anchor[k]) is int and anchor[k]==0 for k in ("ordersSent","cancelsSent","positionChangesSent")),"mutation counters")
    require(replay["formalDdAdmissible"] is False,"authority promotion")
    t=anchor["observedAt"];v=anchor["venueTime"]
    require(type(t) is int and type(v) is int,"clock type")
    lo,hi=sorted((t,v))
    require(replay["start"]<=lo<=hi<replay["endExclusive"],"out of replay scope")
    pos=collections.defaultdict(F);ts=[]
    for e in replay["events"]:
        et=e["time"];require(type(et) is int and replay["start"]<=et<replay["endExclusive"],"event scope");ts.append(et)
        require(not lo<=et<=hi,"event between observation clocks")
        if e["kind"]=="FILL" and et<lo:
            require(bool(e["symbol"]) and e["signedQuantity"] is not None,"fill shape")
            pos[e["symbol"]]+=F(str(e["signedQuantity"]))
    require(ts,"empty replay")
    expected={s:q for s,q in pos.items() if q}
    observed={}
    for row in anchor["positions"]:
        s=row["symbol"];q=F(str(row["positionAmt"]))
        require(row["positionSide"]=="BOTH" and s not in observed and q!=0,"position scope")
        observed[s]=q
    require(observed==expected,"position mismatch")
    return {"observedAtUtc":utc(t),"venueClockDifferenceMs":hi-lo,"capturedEventsBetweenClocks":0,
      "observedNonzeroPositions":len(observed),"exactSymbolQuantityMatches":len(expected),
      "nearestCapturedEventDistanceMs":min(abs(x-t) for x in ts),"walletBalanceVerified":False,
      "costBasisVerified":False,"openOrderIdentityVerified":False}

def audit(root,anchor_path):
    root=root.resolve();anchor_path=anchor_path.resolve()
    require(not root.is_relative_to(REPO) and not anchor_path.is_relative_to(REPO),"private input in repository")
    bsc=source(BSC)["entries"];a=source(ASTER)["entries"];dup=source(DUPLICATE)["entries"]
    require(len(bsc)==7 and all(x["provider"]=="bscscan-recovery" and "tradeId" not in x and "orderId" not in x for x in bsc),"BSC exclusion scope")
    require(len(a)==13 and dup==a,"archive duplicates")
    directory=root/"prewindow-trades-review-20261205"
    m=checked((directory/"recapture-manifest.json").read_bytes(),MANIFEST_PIN)
    require(m["formalDdAdmissible"] is False and m["exit"]==0 and m["invalidFrames"]==0 and len(m["pages"])==18,"manifest scope")
    official=[];seen=set()
    for page in m["pages"]:
        path=(directory/page["file"]).resolve()
        require(path.is_relative_to(directory) and path not in seen,"page path");seen.add(path)
        require(page["status"]==200 and page["kind"]=="pre-trades" and page["endpoint"]=="/fapi/v3/userTrades","endpoint")
        raw=path.read_bytes();require(len(raw)==page["bytes"],"bytes")
        rows=checked(raw,page["sha256"]);require(len(rows)==page["rows"],"rows");official.extend(rows)
    require(len(official)==336,"fill cardinality")
    comparison=compare_fills(a,official)
    e=checked((root/"historical-account-anchor-review-20261204/private-relative-account-events.json").read_bytes(),EVENT_PIN)
    require(len(e["events"])==470,"event cardinality")
    position=compare_positions(checked(anchor_path.read_bytes(),POSITION_PIN),e)
    require(position["exactSymbolQuantityMatches"]==2,"position count")
    return {"schema":"h48-gpt01-archived-prewindow-fills-position/v1",
      "archiveSources":[{"commit":c,"blob":b,"sha256":s} for c,b,s in (BSC,ASTER,DUPLICATE)],
      "bscRecoveryRowsExcluded":7,"duplicateAsterArchiveRowsExcluded":13,
      "officialPrewindowFillRows":336,"officialManifestSha256":MANIFEST_PIN,"archiveComparison":comparison,
      "positionArchiveSha256":POSITION_PIN,"relativeEventsSha256":EVENT_PIN,"positionComparison":position,
      "additionalOfficialFillRows":0,"formalDdAdmissible":False,"historicalOpeningStateVerified":False,
      "historicalModeVerified":False,"ownerCertified":False,"orderAuthority":False,"resetAllowed":False,
      "limitations":["Archive BSC history is not ASTER futures evidence; 13 archived ASTER rows already exist in official fills.",
        "Position-only local normalized diagnostic is not stored raw signed API evidence and does not contain wallet balance.",
        "Conditional zero-opening replay agrees at this timestamp only; not proof of inception, mode continuity, cost basis or owner allocation."]}

def selftest():
    from copy import deepcopy
    a={"provider":"AsterDex","action":"BUY","sourceSymbol":"USDT","destSymbol":"X","tradeId":"1","orderId":"2","executedAt":"1970-01-01T00:00:01Z","destAmount":"1","commission":"0.01","commissionAsset":"USDT","maker":False}
    b={"symbol":"XUSDT","id":1,"orderId":2,"time":1000,"side":"BUY","qty":"1","commission":"0.01","commissionAsset":"USDT","maker":False,"realizedPnl":"0"}
    anchor={"status":"ASTER_READONLY_ACCOUNT_DIAGNOSTIC_PASS","observedAt":3000,"venueTime":2990,"ordersSent":0,"cancelsSent":0,"positionChangesSent":0,"positions":[{"symbol":"XUSDT","positionSide":"BOTH","positionAmt":"1"}]}
    replay={"formalDdAdmissible":False,"start":0,"endExclusive":4000,"events":[{"kind":"FILL","time":1000,"symbol":"XUSDT","signedQuantity":"1"}]}
    require(compare_fills([a],[b])["identity"]==1,"fill fixture")
    require(compare_positions(anchor,replay)["exactSymbolQuantityMatches"]==1,"position fixture")
    n=2
    def reject(fn):
        nonlocal n
        try:fn()
        except ValueError:n+=1
        else:raise ValueError("negative fixture accepted")
    for k,v in (("provider","bscscan-recovery"),("tradeId","9"),("destAmount","2"),("commission","0"),("executedAt","1970-01-01T00:00:02Z"),("maker",True),("realizedPnlUsd","1")):
        x=deepcopy(a);x[k]=v;reject(lambda:compare_fills([x],[b]))
    reject(lambda:compare_fills([a,a],[b]));reject(lambda:compare_fills([a],[b,b]))
    for k,v in (("ordersSent",1),("positions",[]),("venueTime",999)):
        x=deepcopy(anchor);x[k]=v;reject(lambda:compare_positions(x,replay))
    x=deepcopy(anchor);x["positions"][0]["positionSide"]="LONG";reject(lambda:compare_positions(x,replay))
    y=deepcopy(replay);y["formalDdAdmissible"]=True;reject(lambda:compare_positions(anchor,y))
    y=deepcopy(replay);y["events"].append({"kind":"FUNDING","time":2995});reject(lambda:compare_positions(anchor,y))
    reject(lambda:checked(b"[]","0"*64))
    return n

if __name__=="__main__":
    parser=argparse.ArgumentParser();parser.add_argument("--root",type=Path);parser.add_argument("--position-archive",type=Path);parser.add_argument("--fixture-only",action="store_true");args=parser.parse_args()
    out={"fixtureTestsPassed":selftest()}
    if not args.fixture_only:
        require(args.root is not None and args.position_archive is not None,"private inputs required")
        out["audit"]=audit(args.root,args.position_archive)
    print(json.dumps(out,sort_keys=True))

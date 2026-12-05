"""Pinned offline evidence intake. Integrity PASS is never an authorization."""
import argparse
import hashlib
import json
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
DOC = REPO / "docs/research/h48-gpt01-official-mtm-20261202"
RAW = {
 "aster-joined-recapture-20261204/linked-raw-manifest.json": ("477e1c4d0606bd1fd03f4c10f178952bc824d820306dced0b84f0aecb4defb32",68),
 "aster-orders-recapture-20261204/recapture-manifest.json": ("765304b04902e17eddf098f98f03dc5dc2b2ebea6cd4515067b61f9c90441732",11),
 "current-account-anchor-review-20261204/recapture-manifest.json": ("81c2fa94e1f6e71b83dbe6e7f6b1e816d0383404fd7daec78bec6603b6aee875",5),
 "anchor-bridge-review-20261204/recapture-manifest.json": ("cff04cd5ca7cc0b895d0245c8c134c4947be8a9290b7c5ab7adca6199f1586c6",2),
 "official-window-coverage-review-20261205/income-page-manifest.json": ("14e8a1aea6325202f730e9b4e81f77b5992fc17c54ca17da7708ce49b8625023",2),
 "prewindow-orders-review-20261205/recapture-manifest.json": ("3684c66084380191440d905134ee6975b3ead9d49816a329a3c9f7f45ef31a17",15),
 "prewindow-trades-review-20261205/recapture-manifest.json": ("d21443d559727caad7047b67d8fb5d314c9254dcf27d65b6b81cb7f3d959cd7b",18),
 "earliest-boundary-review-20261205/income-boundary-manifest.json": ("90455257cd4fb566a6aba4d87055460b0f7e54da7eddf5e04649d1047ed77d90",4),
 "earliest-boundary-review-20261205/pre-earliest-orders/manifest.json": ("441c044a3c5da6ac34e936a68f1604759c7fed152db0413d92229c772f4daae6",8),
 "mtm-1m-review-20261205/public-mark-1m/manifest.json": ("741006bc1f5d28ac7d260ca26541d18bbc77ccea0a2d72259b05e1613082b0fe",113),
 "mtm-intraminute-envelope-20261205/extra-public-mark-1m/manifest.json": ("5f56d95bfb35336ff7e982498e10898b86c06efe36b37bd069e47cb4d68a1fca",76),
}
DERIVED = {
 "historical-account-anchor-review-20261204/private-relative-account-events.json": ("e2f61d3d78f417bfe1f0dfc82aa30f9852f41aa49389402f2d0c20d9b5ae3deb","events",470),
 "mtm-1m-review-20261205/private-conditional-1m-mtm.json": ("f29f065a001b66eef45a14317cc7ed30adfde3478c349b4f3681acc21cc579a7","points",109895),
 "mtm-intraminute-envelope-20261205/private-envelope.json": ("927230e1b67b6fd58030587538d8e389a5c67768d0b286e49814eb4c364298c9","intervals",109894),
 "historical-peer-anchor-join-20261205/private-anchor-reconciliation.json": ("184406b445e274116abd1b93f33e6c797d9135e81e79082c2e9237f339e198c0",None,2),
}
DOC_PINS = {
 "manifest.json":"54f4300c55c69b083a1d3a8bf05b631398bc004e73bc8612d7f3862ac45d97f6",
 "aster-historical-mtm-evidence-manifest.json":"f0f1410a4668d43e165c9ce5183f90894228b50708b35f3c3e786334525af03a",
 "aster-official-window-coverage-review.json":"b861ec0b713bdaa530d675ce002a7f41e11771e43f118bdb3197cc66bd36e993",
 "aster-prewindow-boundary-review.json":"00e1217f3bdef555b1361a346a7db1aad0f5904c03044583b05b7ef69b9b3dba",
 "aster-one-minute-mark-review.json":"ebd9073b4518132c5caf04d1353fc2690b42f433781a8d40bf9b402ab35841dd",
 "aster-historical-anchor-intraminute-review.json":"254aef7eb509d2b00d8d587b6f1ab8ec5a69e424ba8cf944c6b18d45838a068c",
 "aster-event-clock-review.json":"6c9bb6e3fa8562ec82489c3b84c72bac1b110036444b22190ec155569d1d8c7b",
 "aster-earliest-boundary-review.json":"109312004b26bdf271a8ad8270eafbcb25ed0b6427ed0a78f99d9d37bc8eb1c9",
 "aster-reverse-entry-manual-review.json":"67831af0976aad42e483d443f6de3aae18221c162bf1941d3c9afc7a39f17655",
 "aster-current-anchor-bridge-review.json":"d9e7aa164e11befb34b1bad27a1060fdd3375dccd6b02b4a04e6b013bfe80a43",
}
RUNNERS=("FET","HYPE","IDLE","PENGU","Q102","V4","V52")

def require(ok, reason):
    if not ok: raise ValueError(reason)

def load(root, rel, pin):
    root=root.resolve();p=(root/rel).resolve()
    require(p.is_relative_to(root), "path escape")
    raw=p.read_bytes()
    require(hashlib.sha256(raw).hexdigest()==pin,"digest mismatch")
    return json.loads(raw),len(raw)

def denied(x):
    require(type(x) is dict and x.get("formalDdAdmissible") is False,"formal gate")
    for k in ("orderAuthority","ownerCertified","mtmCertified","resetAllowed","officialAccountObservation","observedPath"):
        if k in x: require(x[k] is False,"authority promotion")

def audit(root):
    root=root.resolve();require(not root.is_relative_to(REPO),"private root inside repo")
    docs={}
    for name,pin in DOC_PINS.items():
        x,_=load(DOC,name,pin);denied(x);docs[name]=x
    require(docs["manifest.json"]["runnerCumulativeMtm"]=={r:None for r in RUNNERS},"null runner contract")
    counts={};verified=0
    for rel,(pin,n) in RAW.items():
        x,_=load(root,rel,pin)
        if "formalDdAdmissible" in x: denied(x)
        require(not x.get("failures") and x.get("invalidFrames",0)==0 and x.get("exit",0)==0,"capture failure")
        linked="responses" in x;pages=x["responses"] if linked else x["pages"]
        require(len(pages)==n,"page count")
        seen=set();rows=0
        for v in pages:
            path=v["path"] if linked else str(Path(rel).parent/v["file"])
            require(path not in seen,"duplicate page");seen.add(path)
            require(v["httpStatus"]==200 and v["method"]=="GET" if linked else v["status"]==200,"HTTP result")
            obj,size=load(root,path,v["sha256"])
            if "bytes" in v:require(size==v["bytes"],"byte count")
            actual=len(obj) if isinstance(obj,list) else len(obj["rows"]) if isinstance(obj,dict) and isinstance(obj.get("rows"),list) else 1
            require(actual==v.get("rowCount",v.get("rows")),"row count")
            rows+=actual;verified+=1
        counts[rel]={"pages":n,"rows":rows}
    for rel,(pin,key,n) in DERIVED.items():
        x,_=load(root,rel,pin)
        if isinstance(x,dict): denied(x)
        require(len(x if key is None else x[key])==n,"derived count")
    review=docs["aster-prewindow-boundary-review.json"]
    require((review["combinedCapturedFillRows"],review["combinedCapturedOrderRows"],review["combinedIncomeRows"])==(529,641,1142),"combined count")
    require(docs["aster-one-minute-mark-review.json"]["reconstruction"]["gridPoints"]==109895,"grid count")
    require(docs["aster-reverse-entry-manual-review.json"]["review"]["runnerCandidates"]==185,"candidate count")
    return {"status":"EVIDENCE_INTEGRITY_PASS_FORMAL_DD_BLOCKED","verifiedRawResponsePages":verified,"verifiedRawManifests":len(RAW),"verifiedDerivedFiles":len(DERIVED),"verifiedHistoricalDocuments":len(DOC_PINS),"pageSummary":counts,"formalDdAdmissible":False,"orderAuthority":False,"ownerCertified":False,"runnerCumulativeMtm":{r:None for r in RUNNERS},"resetAllowed":False}

def selftest():
    failures=0
    def rejects(fn):
        nonlocal failures
        try:fn()
        except (ValueError,OSError):failures+=1
        else:raise ValueError("negative fixture accepted")
    for value in (True,1,None,"false"):
        rejects(lambda:denied({"formalDdAdmissible":value}))
    rejects(lambda:denied({"formalDdAdmissible":False,"orderAuthority":True}))
    rejects(lambda:denied({"formalDdAdmissible":False,"officialAccountObservation":True}))
    with tempfile.TemporaryDirectory() as td:
        r=Path(td);(r/"a.json").write_bytes(b"[]")
        pin=hashlib.sha256(b"[]").hexdigest();require(load(r,"a.json",pin)[0]==[],"valid fixture")
        rejects(lambda:load(r,"a.json","0"*64))
        rejects(lambda:load(r,"missing.json",pin))
        rejects(lambda:load(r,"../a.json",pin))
    return failures+1

if __name__=="__main__":
    parser=argparse.ArgumentParser();parser.add_argument("--root",required=True,type=Path);args=parser.parse_args()
    print(json.dumps({"fixtureTestsPassed":selftest(),"audit":audit(args.root)},sort_keys=True))

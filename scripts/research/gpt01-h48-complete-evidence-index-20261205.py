"""Additional saved-response inventory; neither completeness of venue history nor DD authority."""
import argparse, hashlib, json, runpy
from fractions import Fraction as F
from pathlib import Path

P=Path(__file__).resolve()
BASE=P.with_name("gpt01-h48-mtm-evidence-intake-20261205.py")
ADDITIONAL={
 "aster-signed-recapture-20261204-v2/recapture-manifest.json":("604a4dc055bcbf6681b3003655bdb92be8266660a134db402a78425e5e4db9f8",22,560,"SIGNED"),
 "aster-trade-recapture-20261204/recapture-manifest.json":("db39c1baa9c9c4ab98760a332affd9f6cc3ba9d59b38b3290f06a2802daa0887",57,193,"SIGNED"),
 "aster-hype-public-recapture-20261204/mark_1h-manifest.json":("fdbd4388e796f455c1e36f2f3941f656e98f28f3fa79099f64ef2004f3f1a6ff",4,1832,"LEGACY_PUBLIC"),
 "aster-hype-public-recapture-20261204/trade_1h-manifest.json":("ed89eb5c3817feaf8984c8a3d6ff47a280cab4a7e59ddf3f7c01ea5825d253c8",4,1832,"LEGACY_PUBLIC"),
 "aster-hype-public-recapture-20261204/mark-5m/manifest.json":("ce77c278c054d678ef4f8516dddd97e572a4acf48facbc8982d1e3653a43a653",22,21979,"LEGACY_PUBLIC"),
 "mtm-gap-review-20261205/public-mark-1h/manifest.json":("7f6b37d9a36489185f841880b2133c6287e356b072caafdd0b5de0754d276ab3",26,12005,"PUBLIC"),
 "mtm-5m-review-20261205/public-mark-5m/manifest.json":("c2fa27cdaaedbfbce8a1855eaa5c64ebed03b0409bd0e6a58698b8f745d90215",71,12389,"PUBLIC"),
}
EMPTY="aster-signed-recapture-20261204/recapture-manifest.json"
EXTRA_DERIVED={
 "mtm-gap-review-20261205/private-conditional-hourly-mtm.json":("4a82621361e8b9a8124292b249a2696e732f77278a73a5ba5e3a74b72565b6fd","points",1832),
 "mtm-5m-review-20261205/private-conditional-5m-mtm.json":("3f55fcd151b48791514952ca88dd9cb89642f4d9c6784af28fea31aa23a80f9f","points",21979),
 "historical-account-anchor-review-20261204/private-direct-marks.json":("bd9f4f83d8bd30a07f9cb3c10054d956ef0a6a53e41e445073c1a7bdcd37ac86","marks",29006),
 "historical-account-anchor-review-20261204/private-equity-records.json":("3b769b5533ef2c4e92b1473d2cc18d6cb5bc7a7eeb7969f75112a01413830270","points",9609),
}

def require(ok,msg):
    if not ok:raise ValueError(msg)

def status_ok(kind,page):
    if kind=="LEGACY_PUBLIC":return "status" not in page and "bytes" not in page
    return page.get("status")==200 and type(page.get("bytes")) is int

def register(index,path,pin):
    require(path not in index or index[path]==pin,"conflicting repeated response")
    index[path]=pin

def audit(root):
    root=root.resolve()
    require(hashlib.sha256(BASE.read_bytes()).hexdigest()=="fefa9b04a6d5d7020485e8a6a3a7299f5d9d04d7942b9ca1e1ebfde8cf62ffe8","base script pin")
    base=runpy.run_path(str(BASE));load,denied=base["load"],base["denied"]
    initial=base["audit"](root)
    require(initial["verifiedRawResponsePages"]==322 and initial["formalDdAdmissible"] is False,"base audit")
    index={};refs=0
    for rel,(pin,n) in base["RAW"].items():
        m,_=load(root,rel,pin);linked="responses" in m
        for v in m["responses"] if linked else m["pages"]:
            path=v["path"] if linked else str(Path(rel).parent/v["file"])
            register(index,str((root/path).resolve().relative_to(root)),v["sha256"]);refs+=1
    results={};legacy=0;hype={}
    for rel,(pin,n,total,kind) in ADDITIONAL.items():
        m,_=load(root,rel,pin);denied(m);require(len(m["pages"])==n and not m.get("error") and not m.get("failures") and m.get("invalidFrames",0)==0 and m.get("exit",0)==0,"capture incomplete")
        count=0;seen=set();closes={}
        for v in m["pages"]:
            path=str(Path(rel).parent/v["file"]);require(path not in seen,"duplicate path");seen.add(path)
            require(status_ok(kind,v),"response metadata contract")
            obj,size=load(root,path,v["sha256"]);require(isinstance(obj,list) and len(obj)==v["rows"],"rows")
            if kind!="LEGACY_PUBLIC":require(size==v["bytes"],"bytes")
            else:
                legacy+=1;step={"1h":3600000,"5m":300000}[m["interval"]];q=v["query"];require(q["symbol"]=="HYPEUSDT" and q["interval"]==m["interval"],"HYPE scope")
                for row in obj:
                    t=row[0];require(type(t) is int and t%step==0 and q["startTime"]<=t<=q["endTime"] and row[6]==t+step-1 and t not in closes,"bar identity")
                    o,hi,lo,c=(F(str(row[i])) for i in (1,2,3,4));require(lo>0 and lo<=min(o,c) and hi>=max(o,c),"OHLC")
                    closes[t]=c
            count+=len(obj);refs+=1;register(index,str((root/path).resolve().relative_to(root)),v["sha256"])
        require(count==total,"total rows")
        if kind=="LEGACY_PUBLIC":
            require(len(closes)==total and sorted(closes)==list(range(m["startMs"],m["endExclusiveMs"],step)),"legacy bar grid")
            hype[rel]=sum(t+step<=m["endExclusiveMs"] for t in closes)
        results[rel]={"pages":n,"rows":count,"httpStatusAndByteCountRecorded":kind!="LEGACY_PUBLIC"}
    empty,_=load(root,EMPTY,"f705698c3af9186c230c32de2f7cc3923906cfb35fd45c6f172e86d1b48b74f2");denied(empty);require(empty["pages"]==[],"failed capture cannot count")
    for rel,(pin,key,n) in EXTRA_DERIVED.items():
        x,_=load(root,rel,pin);require(len(x[key])==n,"derived row count")
    allman={str(p.relative_to(root)).replace(chr(92),"/") for p in root.rglob("*manifest.json") if p.is_file()}
    require(allman==set(base["RAW"])|set(ADDITIONAL)|{EMPTY},"unreviewed manifest inventory")
    require(refs==528 and len(index)==460 and legacy==30,"reference accounting")
    return {"status":"SAVED_EVIDENCE_INDEX_PASS_FORMAL_DD_BLOCKED","rawManifestInventory":len(allman),"acceptedManifests":len(allman)-1,"excludedEmptyCaptureManifests":1,"responseReferences":refs,"uniqueSavedResponseFiles":len(index),"reusedReferences":refs-len(index),"legacyPublicResponsesWithoutStoredStatusOrByteCount":legacy,"extraManifestReview":results,"hypeClosedBarsBeforeCutoff":hype,"additionalDerivedFiles":len(EXTRA_DERIVED),"formalDdAdmissible":False,"ownerCertified":False,"orderAuthority":False,"resetAllowed":False}

def selftest():
    require(status_ok("PUBLIC",{"status":200,"bytes":2}),"valid status")
    require(not status_ok("PUBLIC",{"status":200}),"missing bytes")
    require(not status_ok("SIGNED",{"status":401,"bytes":2}),"failed status")
    require(status_ok("LEGACY_PUBLIC",{}),"legacy metadata")
    require(not status_ok("LEGACY_PUBLIC",{"status":200}),"legacy distinction")
    x={};register(x,"a","pin");register(x,"a","pin");require(len(x)==1,"dedup")
    try:register(x,"a","other")
    except ValueError:pass
    else:raise ValueError("conflict accepted")
    return 7

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--root",type=Path,required=True);a=p.parse_args();print(json.dumps({"fixtureTestsPassed":selftest(),"audit":audit(a.root)},sort_keys=True))

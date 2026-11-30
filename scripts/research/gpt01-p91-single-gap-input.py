"""Prepare the user-approved single invalid ASTER BTC H1 replacement for P91 research.
No venue dispatch, no strategy modifications. Original market inputs remain untouched."""
import gzip,hashlib,json,subprocess,sys
from pathlib import Path
CORE="60af123f162e3f10382092f65e4b6528eadf28fe"
P="docs/research/stable4-dd30-gpt01/"
T=1757768400000
def sha(b):return hashlib.sha256(b).hexdigest()
def main(old,btc,out):
    def pinned(p):return subprocess.check_output(["git","show",CORE+":"+P+p])
    oldSummary=pinned("p91-strict/T04-summary.json")
    mRaw=pinned("q102/T05-aster-first-binance-gap-data.json")
    m=json.loads(mRaw)
    meta=next(x for x in m["rows"] if x["symbol"]=="BTCUSDT" and x["interval"]=="1h")
    b=old.read_bytes();assert sha(b)==json.loads(oldSummary)["inputSha256"]
    d=json.loads(gzip.decompress(b));br=btc.read_bytes();assert sha(br)==meta["outputSha256"]
    fallback=[r for r in map(json.loads,gzip.decompress(br).splitlines()) if r[-1]=="BINANCE"]
    assert len(fallback)==1 and fallback[0][0]==T
    r=fallback[0][:-1];assert len(r)==11
    def valid(r):
        t,o,h,l,c,v,ct=map(float,r[:7])
        return t%3600000==0 and ct==t+3599999 and 0<l<=min(o,c)<=max(o,c)<=h and v>=0
    bad=[i for i,x in enumerate(d["asterBtc"]) if not valid(x)]
    assert len(bad)==1 and d["asterBtc"][bad[0]][0]==T and valid(r)
    original=d["asterBtc"][bad[0]]
    # The original raw schema contains a trailing ignored field.
    replacement=r+["0"]
    d["asterBtc"][bad[0]]=replacement
    d["inputPins"]={**d["inputPins"],"supplementalVerifiedMixedBtcH1":sha(br),"originalP91Input":sha(b)}
    d["sourceFallback"]={"asterBtc":[{"timestampMs":T,"sourceVenue":"BINANCE","reason":"INVALID_ASTER_OHLC"}]}
    raw=gzip.compress(json.dumps(d,separators=(",",":"),allow_nan=False).encode(),mtime=0)
    out.mkdir(parents=True,exist_ok=True);(out/"market.json.gz").write_bytes(raw)
    report={"schema":"gpt01-p91-single-gap-input/v1","coreCommit":CORE,"originalInputSha256":sha(b),"originalSummarySha256":sha(oldSummary),"mixedManifestSha256":sha(mRaw),"mixedBtcInputSha256":sha(br),"outputSha256":sha(raw),"replacedRows":1,"timestampMs":T,"originalInvalidRow":original,"replacementRow":replacement,"sourceVenue":"BINANCE","validAsterRowsChanged":0,"orderAuthority":False,"venueFillCertified":False,"fullNativeBt":False}
    (out/"intake.json").write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8",newline="\n")
    print("P91_SINGLE_GAP_INPUT",sha(raw))
if __name__=="__main__":main(*map(Path,sys.argv[1:]))

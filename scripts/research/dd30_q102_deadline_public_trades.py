"""Public ASTER aggregate trade and 1m evidence for Q102 strict deadline gaps."""
import gzip,json,subprocess,urllib.request,urllib.parse,hashlib,pathlib,datetime,time,concurrent.futures,decimal
from collections import Counter
REF="d7c2170807c292f9fd0dd0aa6490f50990971b4d"
ALT="a555e507d5c09441daf35c976a90181775cbf07f"
P="docs/research/stable4-dd30-gpt01/"
M=300000
def sha(b):return hashlib.sha256(b).hexdigest()
def git(ref,p):return subprocess.check_output(["git","show",ref+":"+P+p])
def obj(b):return json.loads(gzip.decompress(b))
def get(sym,endpoint,args):
    url="https://fapi.asterdex.com/fapi/v3/"+endpoint+"?"+urllib.parse.urlencode(dict(symbol=sym,**args))
    with urllib.request.urlopen(urllib.request.Request(url,headers={"User-Agent":"Mozilla/5.0"}),timeout=12) as r:
        b=r.read()
    x=json.loads(b);assert isinstance(x,list),str(x)[:150]
    return b,x
def main(out):
    out.mkdir(exist_ok=False)
    r1=git(REF,"q102-aster-first-exits/T05-independent-exits.json.gz")
    r2=git(ALT,"q102-aster-first-overdue-exits/T05-independent-exits.json.gz")
    pairs=[(x,y) for x,y in zip(obj(r1)["rows"],obj(r2)["rows"]) if x["exit"]["status"]=="TIME_EXIT_PRICE_UNAVAILABLE"]
    assert len(pairs)==34
    def case(pair):
        x,y=pair
        sym=x["signal"]["symbol"];t=x["exit"]["observedThrough"];alt=y["exit"]["exitTs"];assert x["entryVenue"]=="ASTER" and t<alt<=t+3600000
        name=f"{sym}-{t}"
        row=dict(symbol=sym,decisionTs=x["decisionTs"],deadline=t,oldReferenceExitTs=alt,side=x["signal"]["side"],orderAuthority=False,venueFillCertified=False)
        try:
            # Read historical public data only. No credentials, no private API.
            b,k=get(sym,"klines",dict(interval="1m",startTime=t-M,endTime=alt-1,limit=100))
            a,z=get(sym,"aggTrades",dict(startTime=t-M,endTime=alt-1,limit=1000))
            assert len(k)==(alt-t+M)//60000 and [int(v[0]) for v in k]==list(range(t-M,alt,60000)),name
            assert all(int(v[6])==int(v[0])+59999 and decimal.Decimal(v[5])>=0 for v in k)
            assert len(z)<1000 and all(t-M<=int(v["T"])<alt and decimal.Decimal(v["q"])>0 and decimal.Decimal(v["p"])>0 for v in z),name
            assert all((int(v["T"]),int(v["a"]))<(int(w["T"]),int(w["a"])) for v,w in zip(z,z[1:])),name
            positive=[v for v in k if decimal.Decimal(v[5])>0]
            assert all(int(v[0])>=t for v in positive),name
            assert positive and z and all(int(v["T"])>=t for v in z),name
            # Each minute must agree in volume and trade range. Public trades
            # are evidence of historical activity, not hypothetical execution.
            for v in k:
                start=int(v[0]);q=[w for w in z if start<=int(w["T"])<start+60000]
                assert sum((decimal.Decimal(w["q"]) for w in q),decimal.Decimal(0))==decimal.Decimal(v[5]),(name,start,"volume")
                if q:
                    prices=[decimal.Decimal(w["p"]) for w in q]
                    assert prices[0]==decimal.Decimal(v[1]) and max(prices)==decimal.Decimal(v[2]) and min(prices)==decimal.Decimal(v[3]) and prices[-1]==decimal.Decimal(v[4]),(name,start,"ohlc")
            first=z[0];targetMaker=x["signal"]["side"]==1
            compatible=next((w for w in z if w["m"]==targetMaker),None)
            observed=((int(first["T"])+M-1)//M)*M
            assert t<observed<=alt
            row.update(status="PUBLIC_TRADE_REFERENCE_VERIFIED",firstTrade=first,firstSameAggressorSide=compatible,firstTradeDelayMs=int(first["T"])-t,accountingClock=observed,minuteRows=len(k),aggTradeRows=len(z),minuteSha256=sha(b),aggSha256=sha(a),firstMinuteOpen=positive[0][1])
            for suffix,data in (("1m",b),("aggTrades",a)):
                (out/(name+"-"+suffix+".json.gz")).write_bytes(gzip.compress(data,mtime=0))
        except Exception as e:
            row.update(status="PUBLIC_TRADE_REFERENCE_UNVERIFIED",error=type(e).__name__+":"+str(e)[:500])
        return row
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as ex:
        rows=list(ex.map(case,pairs))
    report=dict(schema="dd30-q102-deadline-public-trade-evidence/v1",strictSourceRef=REF,overdueSourceRef=ALT,strictTapeSha256=sha(r1),overdueTapeSha256=sha(r2),orderAuthority=False,venueFillCertified=False,rows=rows,counts=dict(Counter(x["status"] for x in rows)),limits=["Historical public trades do not prove bid/ask, order depth, actual fill or hypothetical quantity execution. No future price at deadline. First trade reference is not a new approved exit policy."])
    (out/"receipt.json").write_text(json.dumps(report,indent=2)+"\n",encoding="utf8")
    print("RESULT",report["counts"],flush=True)
    for x in rows:print(x["symbol"],x["deadline"],x["status"],x.get("firstTradeDelayMs"),x.get("error"),flush=True)
if __name__=="__main__":
    import sys
    main(pathlib.Path(sys.argv[1]))

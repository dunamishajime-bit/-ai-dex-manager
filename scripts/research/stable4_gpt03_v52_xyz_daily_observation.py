"""Official Hyperliquid public daily observation audit for V52, never L2 substitution."""
import argparse,datetime,hashlib,json,urllib.request,urllib.error,time
from pathlib import Path
START=1759276800000;END=1790812800000;DAY=86400000
URL="https://api.hyperliquid.xyz/info"
COINS=("xyz:AMZN","xyz:META","xyz:MSFT","xyz:NVDA","xyz:TSLA")
def iso(t):return datetime.datetime.fromtimestamp(t/1000,datetime.timezone.utc).isoformat()
def main():
    p=argparse.ArgumentParser();p.add_argument("--output",type=Path,required=True);p.add_argument("--report",type=Path,required=True);a=p.parse_args()
    a.output.mkdir(parents=True,exist_ok=False)
    results=[]
    for coin in COINS:
        req={"type":"candleSnapshot","req":{"coin":coin,"interval":"1d","startTime":START,"endTime":END-1}}
        try:
            with urllib.request.urlopen(urllib.request.Request(URL,data=json.dumps(req).encode(),headers={"Content-Type":"application/json","User-Agent":"DisDexResearchPublicMarketAudit/1.0"}),timeout=20) as res:raw=res.read()
            rows=json.loads(raw)
            if not isinstance(rows,list) or any(r["s"]!=coin or r["i"]!="1d" for r in rows):raise ValueError("wrong candle identity")
            ts=[int(r["t"]) for r in rows]
            if len(ts)!=len(set(ts)) or any(t%DAY or not START<=t<END for t in ts):raise ValueError("invalid daily clock")
            dest=a.output/(coin.replace(":","-")+".json")
            with dest.open("xb") as f:f.write(raw)
            r={"coin":coin,"status":"PUBLIC_DAILY_RESPONSE","request":req,"rawSha256":hashlib.sha256(raw).hexdigest(),"rows":len(ts),"firstObservedDayUtc":iso(min(ts)) if ts else None,"lastObservedDayUtc":iso(max(ts)) if ts else None,"daysBeforeFirstObservation":(min(ts)-START)//DAY if ts else None,"missingDaysAfterFirstObservation":(END-min(ts))//DAY-len(ts) if ts else None,"nativeL2Certified":False}
        except (urllib.error.URLError,TimeoutError,ValueError,KeyError) as e:
            r={"coin":coin,"status":"UNCONFIRMED_PUBLIC_RESPONSE","errorType":type(e).__name__,"httpStatus":getattr(e,"code",None),"nativeL2Certified":False}
        results.append(r);print(json.dumps(r,sort_keys=True),flush=True)
        if r.get("httpStatus")==429:break
        time.sleep(.6)
    d={"schema":"gpt03-v52-hyperliquid-daily-source-observation/v1","sourceUrl":URL,"sourceDocs":"https://hyperliquid.gitbook.io/Hyperliquid-docs/for-developers/api/info-endpoint","window":[START,END],"sourceClass":"PUBLIC_DAILY_CANDLES_NOT_L2","results":results,"orderAuthority":False,"actualHistoricalL2":False,"fullNativeV52AnnualReplay":False,"limits":["Daily candle first observation is not necessarily exact listing time; absence may reflect source availability. No synthetic history, no assumption of book availability.","Official API retains most recent 5000 candles, daily interval selected for annual observation only. No seconds reference or quote history, no synchronized L2, no queue/fill certification.","No paid archive, API credential, signed request or account access."]}
    with a.report.open("x",encoding="utf8",newline="\n") as f:json.dump(d,f,sort_keys=True,indent=2);f.write("\n")
if __name__=="__main__":main()

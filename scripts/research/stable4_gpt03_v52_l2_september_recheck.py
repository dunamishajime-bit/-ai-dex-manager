"""Bounded recheck of one previously rate-limited monthly V52 hour.
Stop on rate limit, no bulk acquisition or signed requests.
"""
import argparse,collections,datetime,hashlib,json,time
from pathlib import Path
from stable4_v52_public_l2_monthly_dual_venue_coverage_probe import sample,STOCKS,VENUES,second_wednesday
def main():
    p=argparse.ArgumentParser();p.add_argument("--prior",type=Path,required=True);p.add_argument("--report",type=Path,required=True);a=p.parse_args()
    raw=a.prior.read_bytes();prior=json.loads(raw)
    assert prior["allSampleMonths"]["2026-09"]["pairedAllFiveAtSampleHourState"]=="UNKNOWN_RATE_LIMITED"
    rows=[]
    for s in STOCKS:
        for v in VENUES:
            r=sample((2026,9,s,v));rows.append(r)
            print(s,v,r["status"],r.get("httpStatus"),flush=True)
            if r.get("httpStatus")==429:break
            time.sleep(1.2)
        if rows[-1].get("httpStatus")==429:break
    present=lambda r:r["status"] in ("PARQUET_MAGIC_HEADER_ONLY","ZSTD_MAGIC_HEADER_ONLY")
    paired=[s for s in STOCKS if len([r for r in rows if r["symbol"]==s and present(r)])==2]
    d={"schema":"gpt03-v52-bounded-l2-september-recheck/v1","priorReceiptSha256":hashlib.sha256(raw).hexdigest(),"sampleDateUtc":second_wednesday(2026,9),"sampleHourUtc":16,"observedAtUtc":datetime.datetime.now(datetime.timezone.utc).isoformat(),"maximumRequests":10,"executedRequests":len(rows),"stoppedOn429":rows[-1].get("httpStatus")==429,"pairedHeaderSymbols":paired,"results":rows,"statusCounts":dict(collections.Counter(r["status"] for r in rows)),"fullAnnualL2Certified":False,"nativeV52EntryReplayComplete":False,"orderAuthority":False,"limits":["Only four-byte file headers at one hour; no book rows, continuity, fill evidence or proof of annual coverage. 404 and 429 distinct. No bulk downloads."]}
    with a.report.open("x",encoding="utf8",newline="\n") as f:json.dump(d,f,sort_keys=True,indent=2);f.write("\n")
    print("paired header only",paired,flush=True)
if __name__=="__main__":main()

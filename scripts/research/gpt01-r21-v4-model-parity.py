"""Compare R21 independent candidate identity and exit models against V4 replay.
Reports mismatches without rewriting either source ledger."""
import argparse,gzip,json,hashlib,collections,math
from pathlib import Path
def load(p):
 b=p.read_bytes();return json.loads(gzip.decompress(b)),hashlib.sha256(b).hexdigest()
def norm(x):return x.removesuffix("USDT")
def compare(a,b,name):
 r,ash=load(a);v,bsh=load(b)
 rkeys={ (x["candidate"]["route"],norm(x["candidate"]["symbol"]),x["candidate"]["ts"]):x for x in r["models"]}
 vrows=[x for x in v["models"] if x["candidate"]["route"] in ("R21_OLD24","R21_NEW48")]
 vkeys={(x["candidate"]["route"],norm(x["candidate"]["symbol"]),x["entryTs"]):x for x in vrows}
 assert len(rkeys)==len(r["models"]) and len(vkeys)==len(vrows)
 matching=sorted(rkeys.keys()&vkeys.keys());missing=sorted(rkeys.keys()-vkeys.keys());extra=sorted(vkeys.keys()-rkeys.keys())
 differences=[];reasons=collections.Counter()
 for k in matching:
  x,y=rkeys[k],vkeys[k]
  assert x["candidate"]["side"]==y["candidate"]["effectiveSide"]=="SHORT"
  assert math.isclose(x["candidate"]["gross"],y["candidate"]["requestedGross"],abs_tol=1e-12)
  diff={}
  for f in ("entryPrice","exitTs","exitPrice","observedThrough"):
   u,w=x.get(f),y.get(f)
   if u==w:continue
   if isinstance(u,(float,int)) and isinstance(w,(float,int)) and math.isclose(u,w,rel_tol=1e-12,abs_tol=1e-12):continue
   diff[f]=[u,w]
  if x["reason"]!=y["reason"]:reasons[(x["reason"],y["reason"])]+=1
  if len(x["funding"])!=len(y["funding"]) or any(z["ts"]!=w["ts"] or not math.isclose(z["perUnit"],w["perUnit"],abs_tol=1e-12,rel_tol=1e-12) for z,w in zip(x["funding"],y["funding"])):
   diff["funding"]=[x["funding"],y["funding"]]
  if diff:differences.append({"key":k,"reasons":[x["reason"],y["reason"]],"differences":diff})
 return {"market":name,"r21LedgerSha256":ash,"v4LedgerSha256":bsh,"r21Candidates":len(rkeys),"v4R21Candidates":len(vkeys),"matched":len(matching),"onlyR21":missing,"onlyV4":extra,"priceTimingFundingDifferences":differences,"reasonLabelDifferences":[{"r21":a,"v4":b,"count":n} for (a,b),n in reasons.items()],"candidateIdentityEqual":not missing and not extra,"matchedPriceTimingFundingEqual":not differences}
def main():
 p=argparse.ArgumentParser();p.add_argument("root",type=Path);p.add_argument("out",type=Path);args=p.parse_args();root=args.root
 result=[compare(root/"T02-candidates-and-independent-model-exits.json.gz",root/"v4-strict-rank/T03-independent-model-exits.json.gz","HISTORICAL")]
 for b in sorted((root/"v4-synthetic").glob("*/exit/T03-independent-model-exits.json.gz")):
  n=b.parent.parent.name
  a=root/"synthetic"/n/"T02-candidates-and-independent-model-exits.json.gz"
  result.append(compare(a,b,n))
 report={"schema":"gpt01-r21-v4-independent-model-parity/v1","sourceCommit":"41a7674285f6db85714d7030beac9c7c458655ff","orderAuthority":False,"venueFillCertified":False,"fullNativeBt":False,"cases":result,"limitations":["Candidate identity and independent price/time/funding comparison only; not shared-wallet admission parity. Source warmup and global entry batch quality may differ. Reason labels retained separately."] }
 args.out.write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8")
 for r in result:print(r["market"],r["r21Candidates"],r["v4R21Candidates"],r["matched"],len(r["priceTimingFundingDifferences"]),r["reasonLabelDifferences"])
if __name__=="__main__":main()

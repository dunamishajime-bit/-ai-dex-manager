"""Prove bounded monthly-training inputs and audit the exact cache source delta.
Historical evidence only. Does not execute or replace any trade signal."""
import collections,gzip,hashlib,json,math,subprocess,datetime as dt
from pathlib import Path
P=Path("docs/research/stable4-dd30-gpt01/q102")
PIN="41a7674285f6db85714d7030beac9c7c458655ff";H=3600000
def sha(b):return hashlib.sha256(b).hexdigest()
def git(rev,p):return subprocess.check_output(["git","show",rev+":"+p])
def norm(b):return b.decode("utf-8-sig").replace("\r\n","\n")
def main(root):
 ledger=json.loads((P/"T05-d126-reconciled-screen.json").read_bytes())
 old1="lib/disdex-quality102-causal-v1-signal.ts";old4="lib/disdex-quality102-causal-v4-signal.ts";pipeline="lib/disdex-quality102-causal-pipeline.ts"
 new1="scripts/research/gpt01-q102-rolling-cache/v1.ts";new4="scripts/research/gpt01-q102-rolling-cache/v4.ts"
 v1=norm(git(PIN,old1));v4=norm(git(PIN,old4));pipe=norm(git(PIN,pipeline))
 c1=norm(Path(new1).read_bytes());c4=norm(Path(new4).read_bytes())
 marker="// Research-only memoization."
 prefix,suffix=c1.split(marker,1)
 transformed=v1.replace('from "../config/','from "../../../config/').replace('from "./disdex-quality102-causal-pipeline"','from "../../../lib/disdex-quality102-causal-pipeline"').replace('from "./disdex-quality102-causal-selector"','from "../../../lib/disdex-quality102-causal-selector"').replace("function monthlySelection(","function monthlySelectionUncached(")
 assert prefix.strip()==transformed.strip()
 transformed4=v4.replace('from "../config/','from "../../../config/').replace('from "./disdex-quality102-causal-v1-signal"','from "./v1"').replace('from "./disdex-quality102-','from "../../../lib/disdex-quality102-').replace('from "./dd1296-entry-policy"','from "../../../lib/dd1296-entry-policy"')
 assert c4.strip()==transformed4.strip()
 for required in ["const prefix=rows.slice(lo,index+1)","createHash(\"sha256\").update(JSON.stringify(prefix))","JSON.stringify([symbol,month,hash])","monthlySelectionUncached(symbol,prefix,dataCutoffTs)"]:
  assert required in suffix
 for required in ["const start = signalIndex - 336","bars.slice(start, signalIndex + 1)","bars[signalIndex - 336]"]:
  assert required in pipe
 for required in ["monthStartTs - 180 * QUALITY102_DAY_MS","const trainingEndTs = monthStartTs - QUALITY102_HOUR_MS","trainingStartTs - FEATURE_WARMUP_HOURS * QUALITY102_HOUR_MS","index < trainingEndIndex - MAXIMUM_HOLD_HOURS","signalIndex < trainingEndIndex - MAXIMUM_HOLD_HOURS"]:
  assert required in v1
 maps={s:{} for s in ledger["symbols"]};source_hashes={}
 for f in ledger["files"]:
  path=root/f["folder"]/f["file"];raw=path.read_bytes();assert sha(raw)==f["sha256"]
  source_hashes[f["folder"]+"/"+f["file"]]=sha(raw)
  m=maps[f["symbol"]]
  for line in gzip.decompress(raw).splitlines():
   r=json.loads(line);t=int(r[0]);o,h,l,c,v,q=map(float,[r[1],r[2],r[3],r[4],r[5],r[7]])
   ok=t%H==0 and int(r[6])==t+H-1 and all(map(math.isfinite,[o,h,l,c,v,q])) and 0<l<=min(o,c)<=max(o,c)<=h and v>=0 and q>=0
   m[t]=None if t in m or not ok else [t,o,h,l,c,v,q]
 clocks=[x["decisionTs"] for x in ledger["rawScreens"]]
 assert len(clocks)==942 and clocks==list(range(clocks[0],clocks[-1]+H,H))
 bymonth=collections.defaultdict(list)
 for t in clocks:
  d=dt.datetime.fromtimestamp((t-H)/1000,dt.timezone.utc)
  month=int(d.replace(day=1,hour=0,minute=0,second=0,microsecond=0).timestamp()*1000)
  bymonth[month].append(t)
 results=[]
 for sym,m in maps.items():
  # Exact full input validation for all clocks by contiguous union.
  assert all(m.get(t) is not None for t in range(clocks[0]-5400*H,clocks[-1]+H,H)),sym
  for month,ts in sorted(bymonth.items()):
   earliest=month-(180*24+336)*H;last=month-H
   assert all(t-5400*H<=earliest and t-H>=last for t in ts)
   prefix=[m[t] for t in range(earliest,month,H)]
   assert len(prefix)==4656 and all(x is not None for x in prefix)
   results.append({"symbol":sym,"monthStart":month,"earliestTrainingFeatureBar":earliest,"lastTrainingBar":last,"prefixRows":len(prefix),"prefixCanonicalTupleSha256":sha(json.dumps(prefix,separators=(",",":")).encode()),"decisionClocks":len(ts),"firstDecision":min(ts),"lastDecision":max(ts),"allRollingWindowsContainExactPrefix":True})
 assert sum(x["decisionClocks"] for x in results)==942*20
 report={"schema":"gpt01-q102-cache-source-prefix-equivalence/v1","sourceCommit":PIN,"sourcePins":{p:sha(git(PIN,p)) for p in (old1,old4,pipeline)},"cachePins":{p:sha(Path(p).read_bytes().replace(b"\r\n",b"\n")) for p in (new1,new4)},"archivePins":source_hashes,"nativeCodeUnchangedExceptImportsAndMonthlyMemoization":True,"nativeFeatureLookbackHours":336,"monthlyTrainingDays":180,"monthlyPrefixHours":4656,"rollingHours":5400,"readyClocks":942,"blockedClocks":7818,"symbolClockWindowChecks":942*20,"monthSymbolChecks":len(results),"rows":results,"directNativeAllReadyCertified":False,"orderAuthority":False,"fullAnnualReplay":False,"limitations":["Exact source delta and fixed monthly training input coverage audit only. Hashes use normalized tuple serialization, not JS cache key. No direct full-native calls in this audit.","Monthly training function depends on same finite feature prefix and training range; cache does not change candidate features or ranking. Numerical equality at all clocks needs separate selector outputs.","No ASTER prelisting data imputed."]}
 (P/"T05-cache-source-prefix-equivalence.json").write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8",newline="\n")
 print("PREFIX_EQUIVALENCE",report["symbolClockWindowChecks"],report["monthSymbolChecks"])
if __name__=="__main__":
 import sys
 main(Path(sys.argv[1]))

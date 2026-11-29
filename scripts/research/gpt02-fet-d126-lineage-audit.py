"""Reconcile archived FET D126 research veto with frozen FET candidates.
No change to the accepted baseline, no live authority.
"""
import gzip,json,hashlib,sys,ast,subprocess
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
BASE="41a7674285f6db85714d7030beac9c7c458655ff"
H=3600000
archive,research,out=map(Path,sys.argv[1:4])
def sha(b):return hashlib.sha256(b).hexdigest()
def load(p):return json.loads(p.read_bytes())
def rows(p):return [json.loads(l) for l in gzip.decompress(p.read_bytes()).splitlines()]
priorp=research/"D126_TREND_VETO_LONG_SHORT_SPLIT_20261126.json"
prior=load(priorp);assert prior["policy"].startswith("Research only.")
case=prior["FET_LONG_ONLY"]
ap=Path(case["output"])/"D126_COUNTERTREND_VETO_AUDIT.json";ab=ap.read_bytes()
assert sha(ab)==case["veto_audit_sha256"]
a=json.loads(ab);assert a["counts"]=={"reviewed":11,"skipped":1,"missing":0}
source=research/"replay_fet_all_long_only_v3.py";sb=source.read_bytes()
tree=ast.parse(sb)
f=next(x for x in tree.body if isinstance(x,ast.FunctionDef) and x.name=="_d126_trend")
assert not any(isinstance(n,(ast.Import,ast.ImportFrom)) for n in ast.walk(f))
bp=archive/"aster-public-v3-h1/FETUSDT-1h-20250924-20261001.jsonl.gz"
bars={int(b[0]):[float(x) for x in b[:8]] for b in rows(bp)}
cp=ROOT/"docs/research/gpt02-secondary-20261129/integration-tapes/FET-candidates.jsonl.gz"
cs=rows(cp);assert len(cs)==11
def bar(symbol,t):
    assert symbol=="FETUSDT"
    return bars.get(t)
ns={"H":H,"bar":bar}
exec(compile(ast.fix_missing_locations(ast.Module(body=[f],type_ignores=[])),"<archived-pure-trend>","exec"),ns)
result=[]
for c in cs:
    t=c["entryTs"]
    x={"t":t,"symbol":c["symbol"]}
    status,ret=ns["_d126_trend"](x)
    assert status!="MISSING"
    required=set()
    for n in (24,12,6):
        end=t//(n*H)*n*H
        required.update(range(end-(n+1)*H,end,H))
    assert required<=bars.keys() and max(required)+H<=t
    result.append({"entryTs":t,"symbol":c["symbol"],"trend":status,"returns":ret,"researchVeto":status=="BEAR","fullWindowComplete":True})
v=[r for r in result if r["researchVeto"]]
assert len(v)==1 and v[0]["entryTs"]==a["removed"][0]["t"]
assert all(abs(x-y)<1e-12 for x,y in zip(v[0]["returns"],a["removed"][0]["returns"]))
refs={}
for bps in ("10","30"):
    files=list(Path(case["output"]).glob(f"*_{bps}BPS_SUMMARY.json"));assert len(files)==1
    assert sha(files[0].read_bytes())==case[bps]["source_sha256"]
    refs[bps]={"baseline":prior["BASE"][bps],"fetVeto":case[bps]}
r={"schema":"gpt02-fet-d126-lineage-audit/v1","orderAuthority":False,"adopted":False,"productionModified":False,"fixedSourceSha":BASE,"archiveSummarySha256":sha(priorp.read_bytes()),"archiveScriptSha256":sha(sb),"archiveVetoSha256":sha(ab),"h1Sha256":sha(bp.read_bytes()),"candidateSha256":sha(cp.read_bytes()),"verifiedCandidates":len(result),"vetoCount":len(v),"rows":result,"archivedPortfolioCounterfactual":refs,"limitations":["Archived D126 cross-runner test explicitly research only; not an adopted FET policy.","Pure archived trend function replay uses exact fixed ASTER H1 and checks all required completed H1; no direction flip.","Archived portfolio results are fixed-tape research proxies, not current native seven-runner BT; no new portfolio result claimed."]}
with out.open("x",encoding="utf8",newline="\n") as f:json.dump(r,f,indent=2);f.write("\n")
print(json.dumps({k:v for k,v in r.items() if k!="rows"}));print("veto",v)

"""Deterministic public-market model evidence export for GPT04. No private receipts."""
import datetime as dt,gzip,hashlib,json,sys,subprocess
from pathlib import Path
from collections import Counter
from zoneinfo import ZoneInfo
root,out=map(Path,sys.argv[1:3])
out.mkdir(exist_ok=False)
SHA="41a7674285f6db85714d7030beac9c7c458655ff"
ny=ZoneInfo("America/New_York")
early={"2025-11-28","2025-12-24"}
calendar_url="https://ir.theice.com/press/news-details/2024/NYSE-Group-Announces-2025-2026-and-2027-Holiday-and-Early-Closings-Calendar/default.aspx"
def sha(b):return hashlib.sha256(b).hexdigest()
manifest={"schema":"gpt02-integration-handoff/v1","sourceSha":SHA,"orderAuthority":False,"fullNativeSevenRunnerBt":False,"officialFillsProven":False,"files":[],"v52CalendarAudit":{},"blocked":["V52 annual paired L2 and seconds-level reference","Full seven-runner causal peer state and preemption","FET separate H48 hold/trend adoption evidence","HYPE historical tick/authorized sizing","IDLE missing complete TAO history"]}
def pack(rel,expected,transform=None):
    p=root/rel;b=p.read_bytes();rows=[json.loads(l) for l in b.splitlines() if l.strip()]
    assert len(rows)==expected,(rel,len(rows))
    data=b if transform is None else transform(rows)
    name=rel.replace("/","-")+".gz"
    compressed=gzip.compress(data,compresslevel=6,mtime=0)
    (out/name).write_bytes(compressed)
    assert gzip.decompress(compressed)==data
    manifest["files"].append({"file":name,"original":rel,"sourceRows":len(rows),"originalSha256":sha(b),"decodedSha256":sha(data),"gzipSha256":sha(compressed),"bytes":len(compressed),"transformed":transform is not None})
for r,n,o in [("IDLE",849,43800),("FET",11,8760),("HYPE",27,1460)]:
    pack(f"{r}/observations.jsonl",o);pack(f"{r}/candidates.jsonl",n)
    pack(f"funding-v1/{r}-funding.jsonl",n)
for r,n in [("IDLE",849),("HYPE",27)]:pack(f"M5-exits-v2/{r}-m5-exits.jsonl",n)
# Preserve all V52 coverage rows, with separate reference-calendar annotations.
# This does not change frozen production session rules or fabricate native candidates.
def v52(sym):
    def transform(rows):
        counts=Counter()
        for x in rows:
            stamp=dt.datetime.fromisoformat(x["utc"]).astimezone(ny)
            assert x["nativeDecision"] is None and x["modelFill"] is None
            short=stamp.date().isoformat() in early and stamp.hour>=13
            if short and x["sourceRegularSession"]:counts["sourceRegularButExchangeEarlyClosed"]+=1
            actual=x["sourceRegularSession"] and not short
            x["referenceCashRegularSession"]=actual
            x["calendarDifference"]="EARLY_CLOSE_13_ET" if short and x["sourceRegularSession"] else None
            if actual:counts["referenceRegularL2Unknown"]+=1
            if x["sourceRegularSession"]:counts["sourceRegularL2Unknown"]+=1
            if x["binancePreListing"] and actual:counts["referenceRegularBeforeBinanceListing"]+=1
        manifest["v52CalendarAudit"][sym]=dict(counts)
        return ("".join(json.dumps(x,separators=(",",":"))+"\n" for x in rows)).encode()
    return transform
for s in ("AMZN","META","MSFT","NVDA","TSLA"):pack(f"V52/{s}-coverage.jsonl",105120,v52(s))
manifest["calendarReference"]={"url":calendar_url,"dates":sorted(early),"regularCloseEt":"13:00","note":"Reference exchange early closes only; ASTER trading hours and extended-hours liquidity differ. No entry rule modification."}
manifest["counts"]={"candidateRows":887,"cryptoObservations":54020,"v52CoverageRows":525600}
manifest["sourceProofs"]={p:sha(subprocess.check_output(["git","show",SHA+":"+p])) for p in ["config/fetBrk48Runtime.ts","lib/fet-brk48-signal.ts","docs/implementation/H48_NON_HYPE_RESEARCH_CHECKPOINT_20261121.md","docs/research/STABLE4_FET_BRK48_M5_MODEL_PARITY_20261127.json","scripts/disdex_us_equity_calendar.py"]}
manifest["fetFinding"]={"lookbackHours":48,"maxHoldHours":24,"postExitCooldownHours":24,"hardStopPct":5,"status":"FROZEN_BRK48_PARITY_PASS_H48_HOLD_NOT_ADOPTED_IN_PINNED_SOURCE","note":"Do not confuse the Q102 FET-symbol H48 route with the independent FET runner. No adopted policy change."}
(out/"manifest.json").write_text(json.dumps(manifest,indent=2)+"\n",encoding="utf-8")
print(json.dumps({"files":len(manifest["files"]),"compressedBytes":sum(x["bytes"] for x in manifest["files"]),"v52CalendarAudit":manifest["v52CalendarAudit"],"counts":manifest["counts"]}))

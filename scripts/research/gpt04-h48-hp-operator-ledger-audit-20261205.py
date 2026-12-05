"""Historical HP ledger provenance audit. Read-only, no live endpoint invocation.
Optional --approval-issues uses GET only via the already authorized local gh.
Results are aggregates; private identifiers and source rows stay in the process.
"""
from pathlib import Path
from collections import Counter
import argparse,hashlib,json,re,subprocess

PARTITION="fc29b40b79fb62dc2cde6d7d3e08816f060739203525e43a834b73335837f1b9"
TRADES="477e1c4d0606bd1fd03f4c10f178952bc824d820306dced0b84f0aecb4defb32"
ORDERS="765304b04902e17eddf098f98f03dc5dc2b2ebea6cd4515067b61f9c90441732"
REPOSITORY="dunamishajime-bit/-ai-dex-manager"
OLD="e9f69394dacbf9abac63829529462714e8316c56"
NEW="f19205dc85919bafbc252a9430f184aed1c0669e"
PINS={
 OLD:{"app/api/system/auto-trade/manual-run/route.ts":"bffa08ac5830944d300d83260ed36786be19c84c",
      "lib/server/auto-trade-history-db.ts":"8ae4855c479b75000e510ea3fcb7a53b7e3258e6",
      "lib/server/trade-history-db.ts":"0dc009eb9096ea1a6062521cea363918036404ab",
      "lib/server/live-hybrid-autotrade.ts":"777d70ccb9e2b9dcffacdee5845e9f918244fc44"},
 NEW:{"app/api/system/auto-trade/manual-run/route.ts":"3932110c96641de36d1cac49c728baaea7922477",
      "lib/server/auto-trade-history-db.ts":"1b4a737598580f259c00d7ebd501c7a7c2593490",
      "lib/server/trade-history-db.ts":"4624b6a87ea978703b1a4a07f55b6eacc8cfb6ea",
      "lib/server/live-hybrid-autotrade.ts":"4a5911296664e66a62750f5585deecc53162e123",
      "lib/server/trade-history-source.ts":"cdea205bb7c4fb030545abe5a029f1868d6527cc",
      "lib/trade-history-attribution.ts":"f3a84dbd2523ffe7372a1bc6f871102512b79155",
      "app/api/system/trade-history/route.ts":"4f4929e39d31f684e993cd0194b8ec88d275fd4c"}}
def digest(b):return hashlib.sha256(b).hexdigest()
def require(v,msg):
    if not v:raise ValueError(msg)
def read(p,h):
    b=p.read_bytes();require(digest(b)==h,"hash mismatch: "+p.name);return json.loads(b)
def git(repo,*args):
    return subprocess.check_output(["git","-C",str(repo),*args],timeout=45).decode("utf-8-sig")
def walk(x):
    if isinstance(x,list):
        for v in x:yield from walk(v)
    elif isinstance(x,dict):
        yield x
        for v in x.values():yield from walk(v)
def source_audit(repo):
    verified=0
    for ref,paths in PINS.items():
        for path,blob in paths.items():
            require(git(repo,"rev-parse",ref+":"+path).strip()==blob,"source pin mismatch")
            verified+=1
        route=git(repo,"show",ref+":app/api/system/auto-trade/manual-run/route.ts")
        history=git(repo,"show",ref+":lib/server/auto-trade-history-db.ts")
        require('runLiveHybridAutotrade(undefined, { trigger: "manual" })' in route,"manual trigger semantics")
        require("MAX_HISTORY = 120" in history and "entries.slice(0, MAX_HISTORY)" in history,"retention")
    return {"sourceBlobPinsVerified":verified,"sourceRefs":list(PINS),
      "manualRunMeansStrategyEvaluation":True,"actorPassedToRunInManualRoute":False,
      "historyRetentionMaxEntries":120,"runtimeDeploymentForTargetDatesAttested":False}
def load_unknown(root):
    base=root/"aster-orders-recapture-20261204"
    p=read(base/"reverse-entry-manual-review/private-review.json",PARTITION)
    tm=read(root/"aster-joined-recapture-20261204/linked-raw-manifest.json",TRADES)
    om=read(base/"recapture-manifest.json",ORDERS)
    ts={};orders={}
    for page in tm["responses"]:
        if page["kind"]=="userTrades":
            for t in read(root/page["path"],page["sha256"]):
                k=t["symbol"],str(t["id"]);require(k not in ts,"duplicate fill");ts[k]=t
    for page in om["pages"]:
        for o in read(base/page["file"],page["sha256"]):
            k=o["symbol"],str(o["orderId"]);require(k not in orders,"duplicate order");orders[k]=o
    u=[]
    for x in p["unassignedRoundTrips"]:
        for k in ("entryTradeIds","exitTradeIds"):u.extend(ts[x["symbol"],str(i)] for i in x[k])
    for x in p["mixedReversalCloses"]:
        u.extend(ts[x["symbol"],str(x[k])] for k in ("mixedTradeId","closeTradeId"))
    require(len(u)==8 and len({(t["symbol"],str(t["id"])) for t in u})==8
            and len(ts)==193 and len(orders)==306,"archive/partition counts")
    return u,orders
def hp_audit(repo,unknown):
    roots=list(dict.fromkeys(Path(l[9:]) for l in git(repo,"worktree","list","--porcelain").splitlines() if l.startswith("worktree ")))
    files=[];skipped=failures=0;seen=set()
    for root in roots:
        for name in ("auto-trade-history.json","trade-ledger.json","trade-history-git.json"):
            f=root/"data"/name
            if not f.is_file() or f.is_symlink():continue
            try:
                if f.stat().st_size>32*1024*1024:skipped+=1;continue
                raw=f.read_bytes();h=digest(raw)
                if (name,h) in seen:continue
                seen.add((name,h));j=json.loads(raw.decode("utf-8-sig"))
                entries=j.get("entries",[]) if isinstance(j,dict) else j
                if not isinstance(entries,list):entries=[]
                exact=set();oi_set=set();ti_set=set();actors=Counter();manual=0
                for row in walk(j):
                    if row.get("trigger")=="manual":manual+=1
                    for t in unknown:
                        sym=t["symbol"];base=sym.removesuffix("USDT")
                        if not (row.get("symbol") in (sym,base) or row.get("sourceSymbol") in (sym,base) or row.get("destSymbol") in (sym,base)):continue
                        oi=str(row.get("orderId",""))==str(t["orderId"])
                        ti=str(row.get("tradeId",""))==str(t["id"])
                        k=sym,str(t["id"])
                        if oi:oi_set.add(k)
                        if ti:ti_set.add(k)
                        if oi and ti:
                            exact.add(k)
                            for a in ("actor","operator","owner","approvalId","requestId","receipt","clientOrderId","signature"):
                                if a in row:actors[a]+=1
                files.append({"name":name,"sha256":h,"entries":len(entries),"manualTriggerRecords":manual,
                 "orderSymbolMatches":len(oi_set),"tradeSymbolMatches":len(ti_set),"bothIdSymbolMatches":len(exact),
                 "actorFieldsOnExactMatches":dict(actors)})
            except (OSError,ValueError,TypeError):failures+=1
    return {"worktreeRoots":len(roots),"uniqueHpDataFiles":len(files),"oversizeSkipped":skipped,
            "readOrParseFailures":failures,"files":sorted(files,key=lambda x:(x["name"],x["sha256"]))}
def gh(*args):
    q=subprocess.run(["gh","api","--method","GET",*args],capture_output=True,timeout=45)
    require(q.returncode==0,"GitHub GET failed")
    return json.loads(q.stdout),digest(q.stdout)
def approval_audit(unknown,orders):
    prefix="repos/"+REPOSITORY+"/issues/";result=[]
    for issue in (132,317):
        b,bh=gh(prefix+str(issue));pages,ch=gh("--paginate","--slurp",prefix+str(issue)+"/comments?per_page=100")
        cs=[x for page in pages for x in page];require(len(cs)==b["comments"],"comment pagination count mismatch")
        oi=set();ti=set();ci=set();both=set();matching=0
        for row in [b]+cs:
            body=row.get("body") or "";found=False
            for t in unknown:
                s=t["symbol"];o=str(t["orderId"]);i=str(t["id"]);c=orders[s,o].get("clientOrderId")
                if not re.search(r"(?<![A-Z0-9])"+re.escape(s)+r"(?![A-Z0-9])",body,re.I):continue
                x=bool(re.search(r"(?<!\d)"+re.escape(o)+r"(?!\d)",body))
                y=bool(re.search(r"(?<!\d)"+re.escape(i)+r"(?!\d)",body))
                z=bool(c and re.search(r"(?<![A-Za-z0-9_-])"+re.escape(c)+r"(?![A-Za-z0-9_-])",body))
                k=s,i
                if x:oi.add(k)
                if y:ti.add(k)
                if z:ci.add(k)
                if x and y:both.add(k)
                found=found or x or y or z
            if found:matching+=1
        result.append({"issue":issue,"comments":len(cs),"pages":len(pages),"responseCommentCountMatches":True,
            "createdAt":b["created_at"],"issueResponseSha256":bh,"commentsResponseSha256":ch,
            "exactOrderSymbolMatches":len(oi),"exactTradeSymbolMatches":len(ti),"exactClientSymbolMatches":len(ci),
            "exactBothIdSymbolMatches":len(both),"matchingRecords":matching})
    return result
if __name__=="__main__":
    a=argparse.ArgumentParser();a.add_argument("--root",type=Path,required=True)
    a.add_argument("--repo",type=Path,default=Path(__file__).resolve().parents[2]);a.add_argument("--approval-issues",action="store_true")
    x=a.parse_args();repo=x.repo.resolve();root=x.root.resolve();require(not root.is_relative_to(repo),"private archive outside repo required")
    u,o=load_unknown(root)
    out={"schema":"h48-gpt04-hp-operator-ledger-audit/v1","unassignedRows":len(u),"sourceAudit":source_audit(repo),
         "hpArchive":hp_audit(repo,u),"approvalIssueScan":approval_audit(u,o) if x.approval_issues else None,
         "ownerCertified":False,"formalDdAdmissible":False,"orderAuthority":False}
    print(json.dumps(out,sort_keys=True,indent=2))

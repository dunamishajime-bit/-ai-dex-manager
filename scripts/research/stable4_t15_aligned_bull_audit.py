"""Independent annual aligned BULL audit; no execution authority."""
import gzip,hashlib,json,math,pathlib,sys
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def lines(p):
    with gzip.open(p,"rt",encoding="utf8") as f:yield from map(json.loads,f)
def main(root):
    p=root/"summary.json";r=json.loads(p.read_bytes());assert not r["fullSevenRunnerBt"] and not r["orderAuthority"]
    tape=root/"candidate-tape.json.gz";assert sha(tape)==r["candidateTapeSha256"]
    x=json.loads(gzip.decompress(tape.read_bytes()));assert len(x["candidates"])==3995 and len({c["id"] for c in x["candidates"]})==3995
    result={"schema":"stable4-t15-aligned-bull-audit/v1","reportSha256":sha(p),"candidateTapeSha256":sha(tape),"orderAuthority":False,"fullSevenRunnerBt":False,"arms":{}}
    for a in r["results"]:
        k=f'BULL-{a["bps"]}-{a["mode"]}';d=root/k
        for f,h in a["ledgerSha256"].items():assert sha(d/f)==h
        tr=list(lines(d/"trades.jsonl.gz"));de=list(lines(d/"decisions.jsonl.gz"));ad=[x for x in de if x["reason"]=="MODEL_ADMITTED"]
        assert len(de)==3995 and len({x["id"] for x in de})==3995
        assert len(tr)==len(ad)==a["closed"] and a["terminalOpen"]==0
        assert {x["id"] for x in tr}=={x["id"] for x in ad}
        assert math.isclose(10000+sum(x["netPnl"] for x in tr),a["finalEquity"],rel_tol=1e-9,abs_tol=1e-6)
        first={};n=0;peak=10000.;dd=0.;last=None;gross=0;breaches=0
        for m in lines(d/"mtm.jsonl.gz"):
            n+=1
            if last:assert m["atMs"]-last["atMs"]==300000
            eq=m["equity"];peak=max(peak,eq);dd=max(dd,1-eq/peak)
            assert math.isclose(10000+sum(m["runnerMtm"].values()),eq,rel_tol=1e-9,abs_tol=1e-6)
            assert m["dd"]+1e-10>=dd
            for runner,v in m["runnerMaxDd"].items():
                if v>.30+1e-12:first.setdefault(runner,m["atMs"])
            gross=max(gross,m["gross"]);breaches+=m["gross"]>3+1e-9;last=m
        late=sum(x["runner"] in first and x["atMs"]>first[x["runner"]] for x in ad)
        assert late==0 and n==a["mtmRows"]==105121 and a["entryGrossBreaches"]==0
        assert math.isclose(last["dd"],a["maxDd"],abs_tol=1e-10) and math.isclose(last["equity"],a["finalEquity"],abs_tol=1e-6)
        assert breaches==a["markGrossBreachRows"] and math.isclose(gross,a["markGrossMax"],abs_tol=1e-10)
        result["arms"][k]={"closed":len(tr),"mtmRows":n,"admissionsAfterObservedRunnerDD30":late,"firstRunnerCrossing":first,"markGrossBreaches":breaches,"entryGrossBreaches":0,"byRunner":{r:{"closed":sum(x["runner"]==r for x in tr),"netPnl":sum(x["netPnl"] for x in tr if x["runner"]==r),"wins":sum(x["runner"]==r and x["netPnl"]>0 for x in tr)} for r in r["scope"]}}
        print(k,result["arms"][k],flush=True)
    (root/"audit.json").write_bytes((json.dumps(result,sort_keys=True,indent=2,allow_nan=False)+"\n").encode())
if __name__=="__main__":main(pathlib.Path(sys.argv[1]))

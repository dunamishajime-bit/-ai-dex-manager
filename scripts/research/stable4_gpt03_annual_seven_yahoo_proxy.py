"""Annual seven-runner public market diagnostic using frozen T14 crypto tape and Yahoo V52 proxy.
Separate research-only model. No live imports or venue I/O.
"""
import argparse,collections,gzip,hashlib,inspect,json,math,pathlib,subprocess,sys,types
import numpy as np
from stable4_gpt03_v52_yahoo_annual_proxy import load_reference,load_inputs,materialize_peer,SYMS,START,END,M,H
ROOT=pathlib.Path(__file__).resolve().parents[2]
PIN="816c36e09a160b70815b2f570de4a63aae1f1123"
SOURCES={
"stable4_t13_offline_admission":"0fb4290359e9dae19cdda670bbaf9c4cb5edb10a4a2ca265d9605b0ee0c0e217",
"stable4_t16_annual_handoff_audit":"255d12aaa013ec77c6f8315a2299486b2f8b345bf5205677fd602810aa5a3f34",
"stable4_t15_shared_partial_wallet":"b3b0680867a6c08e447737225af0f249aa416e21ef42fac794355259123545cc",
"stable4_t15_aligned_bull_wallet":"04501a9449d03792e95256c583d93cd0e53936e1a9af4530b660aae94fcb09c2",
"stable4_t15_common_six_wallet":"17b897e9db28331fa0f887d462585bf57e3c16faa40a287f761247fc6f23a607",
"stable4_t15_seven_basis_stress":"9cdad22e4d586bb10b26a0254978a580f60c93d5045787473873f19b5546bc5d",
"stable4_t14_annual_public_diagnostic":"f64964076b17340d7a2028a490b97af0b5f25093e56735f2a8ad0af18cf98dbe",
}
REPORT="docs/research/STABLE4_T14_ANNUAL_PUBLIC_DIAGNOSTIC_20261130.json"
REPORT_SHA="98c4e544181666c1c7fd05a911b1166dd2413ae58672e9983f9c0b8d729967b0"
TAPE="docs/research/STABLE4_T14_ANNUAL_PUBLIC_DIAGNOSTIC_TAPE_20261130.json.gz"
TAPE_SHA="e984a0e387f9d8dfbcde062b05c7583cb939dfbb0d848acf2ff6b84174906670"
def sha(b):return hashlib.sha256(b).hexdigest()
def pinned(path,digest):
    b=subprocess.check_output(["git","show",PIN+":"+path],cwd=ROOT)
    if sha(b)!=digest:raise ValueError("peer source mismatch "+path)
    return b
def import_peers(dest):
    dest.mkdir(exist_ok=False)
    for n,h in SOURCES.items():
        (dest/(n+".py")).write_bytes(pinned("scripts/research/"+n+".py",h))
    sys.path.insert(0,str(dest))
    import stable4_t15_seven_basis_stress as seven
    import stable4_t14_annual_public_diagnostic as annual
    return seven,annual
def adapt_source(seven):
    s=seven.source()
    def patch(a,b):
        nonlocal s
        if s.count(a)!=1:raise ValueError("annual joint patch mismatch "+a[:90])
        s=s.replace(a,b)
    patch("market_start=start-10*24*H","market_start=start-M")
    patch('def mark(p,t):return stock.mark(p) if p["runner"]=="V52" else p["entryPrice"] if p["entryTs"]==t else float(bars[p["symbol"]][(t-market_start)//M-1,4])','''def mark(p,t):
        if p["runner"]=="V52":return stock.mark(p)
        price=p["entryPrice"] if p["entryTs"]==t else float(bars[p["symbol"]][(t-market_start)//M-1,4])
        assert math.isfinite(price) and price>0,("MISSING_HELD_MARK",p["id"],t)
        return price''')
    patch('profit=p["partialPnl"]-p["entryFee"]-p["partialFees"]','profit=p["partialPnl"]-p["entryFee"]-p["partialFees"]+p["funded"]')
    patch('"exitFee":p["partialFees"],"funding":0.','"exitFee":p["partialFees"],"funding":p["funded"]')
    patch('sum(p["entryFee"]-p.get("partialPnl",0)+p.get("partialFees",0) for p in active.values())','sum(p["entryFee"]-p.get("partialPnl",0)+p.get("partialFees",0)-p["funded"] for p in active.values())')
    return s
def stock_class(seven):
    s=inspect.getsource(seven.Stock)
    def patch(a,b):
        nonlocal s
        if s.count(a)!=1:raise ValueError("stock patch drift "+a)
        s=s.replace(a,b)
    patch('self.gatebars=p.synthetic_yahoo(r)','self.gatebars=p.ACTUAL_YAHOO_GATE_BARS')
    patch('"SYNTHETIC_ONLY"','"MODELED_ASTER_PREVIOUS_M5_CLOSE"')
    patch('"SYNTHETIC_STOCK_REFERENCE"','"YAHOO_H1_CAUSAL_PROXY"')
    patch('elif not c:reason="NATIVE_REJECTED"','elif not c:reason="NATIVE_REJECTED"\n        elif getattr(self,"volume_gate",None) is not None and not self.volume_gate(c["symbol"],t):reason="DIAGNOSTIC_PRIOR_M5_ZERO_VOLUME"')
    ns=dict(vars(seven));exec(compile(s,"<public_yahoo_stock>","exec"),ns)
    return ns["Stock"],sha(s.encode())
def load_crypto(root,report,x):
    bars={}
    for rel,h in report["marketPins"].items():
        b=(root/rel).read_bytes()
        if sha(b)!=h:raise ValueError("annual public source mismatch "+rel)
        if not rel.startswith("public-v4/") or not rel.endswith("/5m.jsonl.gz"):continue
        sym=rel.split("/")[-2];a=np.full(((END-START)//M+1,6),np.nan)
        for z in map(json.loads,gzip.decompress(b).splitlines()):
            t=int(z[0])
            if START-M<=t<END:a[(t-(START-M))//M]=z[:6]
        bars[sym]=a
    assert all(c["symbol"] in bars for c in x["candidates"] if not c["entryFilter"])
    return bars
def audit(folder,result,tape,stock_a,vol,gate):
    def rec(name):
        with gzip.open(folder/(name+".jsonl.gz"),"rt",encoding="utf8") as f:return list(map(json.loads,f))
    near=lambda a,b:math.isclose(a,b,rel_tol=1e-9,abs_tol=1e-6)
    for name,h in result["ledgerSha256"].items():
        if sha((folder/name).read_bytes())!=h:raise ValueError("ledger digest "+name)
    de=rec("decisions");tr=rec("trades");daily=rec("v52daily");ad={x["id"]:x for x in de if x["reason"]=="MODEL_ADMITTED"}
    cs={x["id"]:x for x in tape["candidates"]};tt={x["id"]:x for x in tr}
    assert len(de)==len(cs)+result["stockDecisions"] and len({x["id"] for x in de})==len(de)
    assert {x["id"] for x in de if x["runner"]!="V52"}==set(cs)
    assert len(tt)==len(tr)==result["closed"] and set(ad)-set(tt)==set(result["terminalOpenIds"])
    fee=result["bps"]/20000.;stock_count=0;zero=collections.Counter();terminal_delta=0.;maxerr=0.
    for id,x in ad.items():
        if x["runner"]=="V52":
            c=x["candidate"];sym=c["symbol"];t=x["atMs"];sg=1 if c["side"]=="BUY" else -1
            i=(t-START)//M;assert stock_a[sym][i,8]
            ep=float(stock_a[sym][i,1])*(1-sg*4/20000)
            assert near(ep,c["entryPrice"]);stock_count+=1
            zero["priorZero"]+=int(vol[sym][i-1]==0);zero["currentZeroRetrospective"]+=int(vol[sym][i]==0)
            if gate:assert vol[sym][i-1]>0
            if id in tt:
                j=(tt[id]["exitTs"]-START)//M
                xp=float(stock_a[sym][j,1])*(1-sg*4/20000)
                assert near(xp,tt[id]["exitPrice"]);xs=[{"fraction":1.,"price":xp}]
            else:xs=[]
            fund=0.
        else:
            c=cs[id];ep=c["entryPrice"];sg=1 if c["side"]=="LONG" else -1
            xs=c["partialExits"] if c["runner"]=="PENGU" else ([{"fraction":1.,"price":c["exitPrice"]}] if id in tt else [])
            # Exact modeled funding quantity may change on partial exits. Ledger
            # funding is reconciled separately against the wallet and fee/PnL.
            fund=tt[id]["funding"] if id in tt else None
        q=x["notional"]/ep;ef=x["notional"]*fee
        gain=sum(sg*q*u["fraction"]*(u["price"]-ep) for u in xs);xf=sum(q*u["fraction"]*u["price"]*fee for u in xs)
        if id in tt:
            v=tt[id];assert near(v["entryPrice"],ep) and near(v["qty"],q) and near(v["entryFee"],ef) and near(v["exitFee"],xf)
            assert near(v["netPnl"],gain-ef-xf+fund)
            maxerr=max(maxerr,abs(v["netPnl"]-(gain-ef-xf+fund)))
        else:
            # terminal cash includes funding on still-open positions; verify via
            # total funding less closed funding at aggregate level.
            terminal_delta+=gain-ef-xf
    terminal_delta+=result["funding"]-sum(v["funding"] for v in tr)
    assert near(result["terminalCash"],10000+sum(v["netPnl"] for v in tr)+terminal_delta)
    assert len(daily)==result["stockDailyTrips"]
    trips={x["at"]//86400000:x["at"] for x in daily}
    assert not any(x["runner"]=="V52" and x["atMs"]//86400000 in trips and x["atMs"]>=trips[x["atMs"]//86400000] for x in ad.values())
    first={};last=None;peak=10000.;dd=0.;drifts=[0,0,0];anydrift=0;n=0
    with gzip.open(folder/"mtm.jsonl.gz","rt",encoding="utf8") as f:
        for z in map(json.loads,f):
            n+=1
            if last:assert z["atMs"]-last["atMs"]==M
            eq=z["equity"];peak=max(peak,eq);dd=max(dd,1-eq/peak)
            assert near(10000+sum(z["runnerMtm"].values()),eq) and z["dd"]+1e-10>=dd
            assert near(z["cryptoGross"]+z["stockGross"],z["gross"])
            drift=[z["cryptoGross"]>3+1e-9,z["stockGross"]>4+1e-9,z["gross"]>4.25+1e-9]
            drifts=[a+b for a,b in zip(drifts,drift)];anydrift+=any(drift)
            for r,v in z["runnerMaxDd"].items():
                if v>.30+1e-12:first.setdefault(r,z["atMs"])
            last=z
    assert n==result["mtmRows"]==105121 and near(last["equity"],result["finalEquity"]) and near(last["dd"],result["maxDd"])
    assert drifts==[result["cryptoDriftRows"],result["stockDriftRows"],result["totalDriftRows"]] and anydrift==result["markGrossBreachRows"]
    assert not any(x["runner"] in first and x["atMs"]>first[x["runner"]] for x in ad.values())
    assert result["entryGrossBreaches"]==0
    return {"cashReconciled":True,"mtmRows":n,"maxTradeComponentError":maxerr,"stockAdmissions":stock_count,"stockZeroVolume":dict(zero),"admissionsAfterObservedRunnerDD30":0,"admissionsAfterV52DailyTrip":0,"byRunner":{r:{"closed":sum(x["runner"]==r for x in tr),"wins":sum(x["runner"]==r and x["netPnl"]>0 for x in tr),"pnl":sum(x["netPnl"] for x in tr if x["runner"]==r)} for r in last["runnerMtm"]},"fundingReconciliation":"Aggregate closed and terminal funding, pinned T14 events, not official account income"}
def main():
    p=argparse.ArgumentParser()
    for n in ("root","docs","output","report"):p.add_argument("--"+n,type=pathlib.Path,required=True)
    a=p.parse_args();out=a.output;out.mkdir(exist_ok=False)
    seven,annual=import_peers(out/"peer-source")
    report=json.loads(pinned(REPORT,REPORT_SHA));tape=json.loads(gzip.decompress(pinned(TAPE,TAPE_SHA)))
    assert len(tape["candidates"])==2465 and tape["period"]==[START,END,END]
    bars=load_crypto(a.root,report,tape)
    y,ya,ysha,capsha=load_reference(a.root,a.docs);sa,sr,vol,ages,mp,msha,active=load_inputs(a.root,a.docs,y)
    p,adapted=materialize_peer([{"start_ms":r[0],"close":r[4]} for r in y["AMZN"]])
    Stock,stocksha=stock_class(seven);source=adapt_source(seven)
    ns=dict(vars(seven.base));ns["RUNNERS"]=("V52","PENGU","V4","Q102","FET","HYPE","IDLE");ns["PRIORITY"]={k:i for i,k in enumerate(ns["RUNNERS"])}
    exec(compile(source,"<annual_seven_public_replay>","exec"),ns)
    overlay={s:(np.zeros(len(sa[s])),np.full(len(sa[s]),4.),np.full(len(sa[s]),200000.)) for s in SYMS}
    result={"schema":"gpt03-annual-seven-yahoo-proxy/v1","orderAuthority":False,"fullNativeSevenRunnerBt":False,"actualHistoricalL2":False,"officialMtmCertified":False,"period":[START,END],"peerCommit":PIN,"peerSourcePins":SOURCES,"cryptoReportSha256":REPORT_SHA,"cryptoTapeSha256":TAPE_SHA,"jointSourceSha256":sha(source.encode()),"stockAdapterSha256":stocksha,"v52PeerAdapterSha256":adapted,"referenceAudit":ya,"referenceManifestSha256":ysha,"gapCaptureSha256":capsha,"asterManifestSha256":msha,"stockMarketPins":mp,"scope":list(ns["RUNNERS"]),"cryptoBaseline":report["results"],"results":[],"limits":["T14 frozen partial candidate union: Q102 missing 7818 native clocks, IDLE history blocked, HYPE sizing assumed, FET24. Not a full native annual replay.","V52 Yahoo H1 confirmed-price proxy + previous ASTER M5 close. Modeled 4bps spread, 200000 depth, instant full fills, no V52 funding or historical L2, no native tick latency/queue/pending.","V52 native V11/V50 extracted methods evaluated at joint equity; stock priority from T15. Gross crypto3 stock4 total4.25, runner cumulative DD30, V52 daily3.5, existing modeled crypto daily7.5 retained. No virtual preemption or production change.","Prior-volume gate is separate diagnostic, no strategy adoption. Historical funding only T14 verified public proxy rates; not actual income."]}
    for gate in (False,True):
        for bps in (10,30):
            for mode in ("FIXED_INITIAL","CURRENT_EQUITY"):
                methods,risk,yahoo=p.load_methods();stock=Stock(p,sa,sr,overlay,methods,risk,yahoo)
                if gate:stock.volume_gate=lambda sym,t: (t-START)//M>0 and vol[sym][(t-START)//M-1]>0
                d=out/f"{'PRIOR_VOLUME' if gate else 'BASE'}-{bps}-{mode}"
                z=ns["replay"](tape,bars,bps,mode,d,stock)
                z["priorVolumeDiagnostic"]=gate;z["audit"]=audit(d,z,tape,sa,vol,gate);result["results"].append(z)
                print("JOINT",gate,bps,mode,z["finalEquity"],z["maxDd"],z["closed"],z["wins"],z["audit"]["stockAdmissions"],flush=True)
                (out/"summary.json").write_text(json.dumps(result,sort_keys=True,indent=2,allow_nan=False)+"\n",encoding="utf8",newline="\n")
    with a.report.open("x",encoding="utf8",newline="\n") as f:json.dump(result,f,sort_keys=True,indent=2,allow_nan=False);f.write("\n")
if __name__=="__main__":main()

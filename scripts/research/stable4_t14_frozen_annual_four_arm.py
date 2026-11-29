"""T14: frozen R26 annual model, 4 sizing/cost arms. Offline, not native certification."""
from __future__ import annotations
import collections,csv,hashlib,json,math,pathlib
import stable4_idle_r26_only_all_runner_ab_replay as prior

OUT=pathlib.Path.home()/"disdex-t14-frozen-annual-four-arm-20261129"
REPORT="STABLE4_T14_FROZEN_ANNUAL_FOUR_ARM_20261129.json"
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def once(s,a,b):return prior.require_once(s,a,b,"T14")
def patch_engine(s):
    # In FIXED_INITIAL, requested strategy gross targets initial capital,
    # while admission/headroom is always measured against current marked equity.
    anchor='   if (r21_local_ok and not r21_reserved and not r21_sidecar and s=="V4"'
    # Insert before local R21 checks, after the original compound sizing block.
    old='   isr21=c["route"].startswith("R21_")'
    sizing="""   if T14_FIXED_INITIAL:
    g=t14_fixed_gross(c,eq,used_crypto,used_stock,used_total)
"""
    s=once(s,old,sizing+old)
    # Preemption may change current equity and remaining capacity.
    old='    daily=(snap is None) or latched'
    assert s.count(old)==2,s.count(old)
    s=s.replace(old,old+'\n    if T14_FIXED_INITIAL:\n     gs=mtm_gross_state(t,eq)\n     if gs is None:used_crypto=used_stock=used_total=usedv4=usedv4rec=float("inf")\n     else:used_crypto=gs["crypto"];used_stock=gs["stock"];used_total=gs["total"];usedv4=gs["v4"];usedv4rec=gs.get("v4_recovery",0.0)\n     g=t14_fixed_gross(c,eq,used_crypto,used_stock,used_total)')
    old='def simulate(name,bps,priority,include_v4):'
    new='''T14_FIXED_INITIAL=False
def t14_fixed_gross(c,eq,used_crypto,used_stock,used_total):
 if eq is None or not math.isfinite(eq) or eq<=0:return 0.
 factor=10000./eq
 if c["s"]=="FET":return max(0.,min(factor,CRYPTO_CAP-used_crypto,TOTAL_CAP-used_total))
 if c["s"]=="V52":return max(0.,min(2.*factor,(STOCK_CAP-used_stock)/1.002,(TOTAL_CAP-used_total)/1.002))
 return c["gross"]*factor
'''+old
    s=once(s,old,new)
    s=once(s,'wr(pp+"_EQUITY_30MIN.csv",hourly[::72],','wr(pp+"_EQUITY_30MIN.csv",hourly,')
    return s
def main():
    ref=prior.load_sha_pins()
    OUT.mkdir(exist_ok=False)
    script=(prior.ARCHIVE/prior.FILES["wrapper"][0]).read_text(encoding="utf8")
    head=script[:script.index("# Reconstruct R21 candidates without modifying archived files.")]
    mid=script[script.index("# Reconstruct R21 candidates without modifying archived files."):script.index("arms=[('R21_ONE'")]
    head=once(head,"assert not P23.exists() and not O23.exists()","assert P23.is_file() and O23.is_file()")
    head=once(head,"P23.write_text(json.dumps(p23,indent=2),encoding='utf8')","# Immutable reference")
    injection="""assert s.count('O=R/"STABLE4_R26_SINGLE_ARM_REEXEC_RESEARCH_20261127";O.mkdir(exist_ok=False)')==1
s=s.replace('O=R/"STABLE4_R26_SINGLE_ARM_REEXEC_RESEARCH_20261127";O.mkdir(exist_ok=False)', 'O=pathlib.Path(r"__ABS__");O.mkdir(exist_ok=False)')
assert s.count('raw=[c for c in raw if _keep(c)]')==1
s=s.replace('raw=[c for c in raw if _keep(c)]','_owner_pre_r26_filter=tuple(raw)\\nraw=[c for c in raw if _keep(c)]')
s=t14_patch_engine(s)
""".replace("__ABS__",(OUT/"engine").as_posix())
    head=once(head,"compile(s,str(src),'exec')",injection+"\ncompile(s,str(src),'exec')")
    ctx={"__name__":"t14_frozen_offline","__file__":str(prior.ARCHIVE/prior.FILES["wrapper"][0]),"t14_patch_engine":patch_engine}
    exec(compile(head+mid,ctx["__file__"],"exec"),ctx)
    ns=ctx["ns"]; original=ns["_owner_pre_r26_filter"]; filtered=list(ns["raw"])
    assert sum(c["s"]=="IDLE" for c in original)==849
    assert sum(c["s"]=="IDLE" for c in filtered)==197
    old=[x for x in filtered if x["s"]=="V4" and x["route"]=="REC_Y06_REV_D0_T72" and x["side"]=="SHORT"]
    assert len(old)==len(ctx["orig"]) and len(ctx["newraw"])==378
    tape=[c for c in filtered if c not in old]+[ctx["reshape"](c,.30,"NATIVE") for c in ctx["newraw"]]
    assert len({x["id"] for x in tape})==len(tape)
    assert {x["s"] for x in tape}=={"V4","PENGU","Q102","IDLE","FET","HYPE","V52"}
    ns.update(raw=tape,IDLE_RAW_CANDIDATE_HOURS={c["t"] for c in tape if c["s"]=="IDLE"},R21_SLOTS=1,R21_PRIORITY=2,R21_RESERVE=0,R21_NO_PREEMPT=False)
    p91=pathlib.Path(r"C:\Users\dis\Documents\DisDex_Research\WINRATE_DEEP_20261122\results\PRISM7_P91_REAL_1Y_BINANCE_TO_ASTER_5M_ACCEPTED_NATIVE_V20_20261122.jsonl")
    assert sha(p91)=="ce82fe3224bc878f24a9fd73a13467572e254d3c523c09537cdaa397a5763398"
    report={"schema":"stable4-t14-frozen-annual-four-arm/v1","status":"ARCHIVED_PRICE_MODEL_NOT_CURRENT_NATIVE_BT","periodUtc":["2025-10-01T00:00:00Z","2026-10-01T00:00:00Z"],"initialCapitalJPY":10000,"grossCaps":{"crypto":3.,"stock":4.,"total":4.25},"candidateCounts":dict(collections.Counter(c["s"] for c in tape)),"archivePins":{k:{"filename":f,"sha256":h} for k,(f,h) in prior.FILES.items()},"p91Sha256":sha(p91),"patchedEngineSha256":hashlib.sha256(ctx["engine_text"].encode()).hexdigest(),"orderAuthority":False,"currentNativeBtComplete":False,"officialFillsCertified":False,"limitations":["Archived candidate and price-proxy tape; not a current-native signal regeneration.","V52 L2 and synchronized reference history unavailable; proxy only.","Original archived risk/fee/funding/exit policies remain; current per-runner DD30 gate parity not established.","FIXED_INITIAL targets initial capital per route; FET/V52 residual sizing bounded by marked-equity headroom; exposure gates use actual current gross. Legacy per-route gross caps can block during drawdown.","Archived exit fee uses entry notional; not current exchange execution fee proof. No historical availability filtering correction."],"arms":{}}
    for mode in ("CURRENT_EQUITY","FIXED_INITIAL"):
        for bps in (10,30):
            folder=OUT/mode/str(bps);folder.mkdir(parents=True)
            ns.update(O=folder,T14_FIXED_INITIAL=(mode=="FIXED_INITIAL"))
            rr=ns["simulate"]("R21_ONE",bps,ns["P"],True)
            fills=prior.rows_of(folder,bps)
            assert len(fills)==rr["modeled_fills"]
            assert all(x["signed_execution_verified"].lower()=="false" for x in fills)
            if mode=="CURRENT_EQUITY":
                oldref=ref["results"]["R21_ONE"][str(bps)]
                for key in ("final_compounded_jpy","max_hourly_dd_pct","modeled_fills","win_rate_pct"):
                    assert math.isclose(rr[key],oldref[key],rel_tol=1e-10,abs_tol=1e-7),(key,rr[key],oldref[key])
                assert rr["admitted_by_runner"]==oldref["admitted_by_runner"]
            else:
                for x in fills:
                    n=float(x["notional_jpy"])
                    assert n>0
                    if x["route"].startswith("R21_"):assert math.isclose(n,3000,rel_tol=1e-10),x
            dd=json.loads((folder/f"R21_ONE_{bps}BPS_RUNNER_DD_ATTRIBUTION.json").read_bytes())
            report["arms"][f"{mode}/{bps}"]={"result":rr,"perRunner":prior.summarized(fills),"runnerDdAttribution":dd["final_max_dd_pct"],"ledgerHashes":{p.name:{"sha256":sha(p),"bytes":p.stat().st_size} for p in sorted(folder.iterdir()) if p.is_file()}}
            (OUT/REPORT).write_text(json.dumps(report,indent=2,sort_keys=True,allow_nan=False)+"\n",encoding="utf8")
            print("T14_ARM",mode,bps,rr["final_compounded_jpy"],rr["max_hourly_dd_pct"],rr["modeled_fills"],rr["win_rate_pct"],flush=True)
    print("T14_FOUR_ARMS_COMPLETE",OUT/REPORT,sha(OUT/REPORT),flush=True)
if __name__=="__main__":main()

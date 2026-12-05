"""Conditional MTM partition bridge; never produces a formal RunnerDdObservation."""
import argparse,json,hashlib,runpy,subprocess
from collections import defaultdict,Counter
from fractions import Fraction as F
from pathlib import Path
H=runpy.run_path(str(Path(__file__).with_name("gpt02-h48-rational-mark-replay-20261205.py")))
req,git,read,rational,apply=(H[k] for k in ("req","git","read","rational","apply"))
MARK_PIN="049e7e8f6f6e92c7423c648fd367d137112309e3"
OWNER_PIN="084855ea5aa9a9b6d692ff1ed7c13bbe63aac7c8"
CASH_SHA="6bccda6df40690ea6b7905d4ccafb860dd3f95e911fbd19f868b3a7445974cbf"
RES="UNASSIGNED_POSITION_MTM"
MARK_PROFILES={
    "5m":(MARK_PIN,"five-minute",300000,71,12389,21979,12149),
    "1m":("3a31080519363f21c2c325068ded7f4857e48135","one-minute",60000,113,61027,109895,60806),
}
FIVE_MIN_PARTITION_SHA="0b4f8fe9251704c7c8648eeff349f3d4e8f10fe5175c5cae38f96983a532ed65"
MAPPING_SOURCE_PIN="f19205dc85919bafbc252a9430f184aed1c0669e"
MAPPING_BLOBS={
    "lib/server/hp-operation-owners.ts":"6206060320b127fc3ae81667ce0f47edda6f8270",
    "lib/v12-v4-peer-state-owners.ts":"aa13bb94f56a2092996352db054e2951e25eeaed",
    "lib/pengu-recovery-v8-protective-orders.ts":"bc4b0ed4f5d2d538bf77ac447a5393fb23375996",
    "lib/server/historical-fill-lineage.ts":"bd74723c2335fb2e297adeb4fd252b0042c40770",
    "lib/disdex-runner-cumulative-dd.ts":"3a9fc313b489c9d7a9d0d90260f753dd5ea8de24",
    "docs/production/STABLE4_DD30_MONITOR_ONLY_ROOT_PLAN_20261123.json":"67bd7d755e4b46b0c07cb6ec599b1d99748ce4b1",
    "lib/server/live-performance-analytics.ts":"4809d5e4351dfa4118bb0f59b1fe3dc1e45291d8",
}
def family_boundary(cash):
    sources={}
    for name,blob in MAPPING_BLOBS.items():
        ref=MAPPING_SOURCE_PIN+":"+name
        req(subprocess.check_output(["git","rev-parse",ref]).decode().strip()==blob,"mapping source blob")
        sources[name]=subprocess.check_output(["git","show",ref]).decode()
    plan=json.loads(sources["docs/production/STABLE4_DD30_MONITOR_ONLY_ROOT_PLAN_20261123.json"])
    req({x["id"] for x in plan["runnerTargets"]}=={"V12_V4","PENGU_V8","QUALITY102_CAUSAL_V1","V52","FET_BRK48_RESIDUAL","IDLE_PRIORITY_SHORT","HYPE_TREND_LONG"},"current plan scope")
    dd=sources["lib/disdex-runner-cumulative-dd.ts"]
    req('["V4","Q102","PENGU","FET","IDLE","HYPE","V52"]' in dd,"DD runner IDs")
    peer=sources["lib/v12-v4-peer-state-owners.ts"]
    req("Legacy V12 is intentionally stopped before V4 cutover" in peer and "V4_RETIRED_V12_NOT_SIGNED_FLAT" in peer and 'r.strategyId!=="V12_X1.00_ALL"' in peer,"legacy boundary")
    recovery=sources["lib/pengu-recovery-v8-protective-orders.ts"]
    req('strategyId: "PENGU_DUAL_LS_V2_FINAL"' in recovery and "PENGU_RECOVERY_V8_PROTECTIVE_FILL_RECONCILED" in recovery,"recovery family evidence")
    hp=sources["lib/server/hp-operation-owners.ts"]
    req(all(x in hp for x in ("V12_V4_EXECUTION_STORE_PATH","PENGU_DUAL_LS_V2_FINAL","FET_BRK48_RESIDUAL","DISDEX_IDLE_PRIORITY_STATE_PATH","V52_ASTER_ONLY_STATE_PATH")),"family source")
    # Names are a source-backed family hint, not a signed historical DD migration.
    family={"V12_V4":"V4","IDLE_PRIORITY_SHORT":"IDLE","PENGU_DUAL_LS_V2_FINAL":"PENGU","PENGU_RECOVERY_V8":"PENGU","V52":"V52","FET_BRK48_RESIDUAL":"FET"}
    count=Counter(x["candidateOrResidual"] for x in cash["rows"] if x["classification"]=="CANDIDATE")
    req(set(count)==set(family)|{"V12_X1.00_ALL"} and count["V12_X1.00_ALL"]==176,"historical labels")
    return {"sourcePin":MAPPING_SOURCE_PIN,"sourcePinsVerified":len(sources),"historicalLabels":dict(count),"familyHintsOnly":family,"unmappedLegacyLabels":["V12_X1.00_ALL"],"legacyCandidateCashRows":count["V12_X1.00_ALL"],"familyHintCashRows":sum(count[k] for k in family),"currentRunnersWithoutCandidateLabels":["Q102","HYPE"],"formalDdMigrationCertified":False,"missingRunnersMayBeZeroFilled":False}

def audit(root,private_root,resolution="5m"):
    root=root.resolve();private_root=private_root.resolve()
    req(all(not p.is_relative_to(Path(__file__).resolve().parents[2]) for p in (root,private_root)),"private roots")
    mark_pin,word,step,page_count,bar_count,grid_count,pair_count=MARK_PROFILES[resolution]
    j=git("aster-"+word+"-mark-review.json",mark_pin)
    req(all(j[k] is False for k in ("formalDdAdmissible","ownerCertified","orderAuthority")),"mark authority")
    a=root/("mtm-"+resolution+"-review-20261205");r=j["reconstruction"]
    req(read(a,"aggregate-"+resolution+"-mtm.json",j["reconstructionAggregateSha256"])==r,"mark aggregate")
    grid=read(a,"private-grid-plan.json",j["plan"]["planSha256"])["grid"]
    ref=read(a,"private-conditional-"+resolution+"-mtm.json",r["privateEvidenceSha256"])
    req(ref["formalDdAdmissible"] is ref["officialAccountObservation"] is False,"reference authority")
    m=read(a/("public-mark-"+resolution),"manifest.json",r["publicManifestSha256"])
    prices={}
    req(m["expectedQueries"]==len(m["pages"])==page_count and not m["failures"] and m["formalDdAdmissible"] is False,"public manifest")
    for pg in m["pages"]:
        q=pg["params"];req(pg["status"]==200 and q["interval"]==resolution,"mark query")
        folder=a/("public-mark-"+resolution);req((folder/pg["file"]).stat().st_size==pg["bytes"],"mark bytes")
        rows=read(folder,pg["file"],pg["sha256"]);req(len(rows)==pg["rows"],"bar rows")
        for x in rows:
            k=(x[6]+1,q["symbol"]);req(k not in prices and x[6]+1==x[0]+step and q["startTime"]<=x[0]<=q["endTime"],"closed mark")
            prices[k]=rational(x[4])
    req(len(prices)==bar_count,"bar count")
    owner=git("aster-reverse-entry-manual-review.json",OWNER_PIN)
    p=read(root,"aster-orders-recapture-20261204/reverse-entry-manual-review/private-review.json",owner["review"]["privateEvidenceSha256"])
    req(owner["formalDdAdmissible"] is owner["ownerCertified"] is p["formalDdAdmissible"] is False,"owner authority")
    owners={(x["symbol"],str(x["orderId"])):x["candidateOwner"] for x in p["owners"]}
    raw=read(root,"aster-joined-recapture-20261204/linked-raw-manifest.json","477e1c4d0606bd1fd03f4c10f178952bc824d820306dced0b84f0aecb4defb32")
    fills={};income={}
    for pg in raw["responses"]:
        for t in read(root,pg["path"],pg["sha256"]):
            k=(t["symbol"],str(t["id"])) if pg["kind"]=="userTrades" else (t["incomeType"],str(t["tranId"]))
            d=fills if pg["kind"]=="userTrades" else income
            req(k not in d,"duplicate source");d[k]=t
    req(len(fills)==193 and len(income)==560,"source count")
    cash=read(private_root,"candidate-income-partition.json",CASH_SHA)
    req(cash["formalOwnerVerified"] is cash["formalDdAdmissible"] is cash["orderAuthority"] is False and cash["sourcePin"]==OWNER_PIN,"cash authority")
    cash_events=[];seen=set();time_differences=0
    for x in cash["rows"]:
        k=(x["incomeType"],str(x["transactionId"]));req(k in income and k not in seen,"cash identity")
        seen.add(k);t=income[k];amount=rational(x["amount"]);req(amount==rational(t["income"]) and x["asset"]==t["asset"]=="USDT" and x["time"]==t["time"] and x["formalOwnerVerified"] is False,"cash source")
        effective=t["time"]
        if k[0] in ("COMMISSION","REALIZED_PNL"):
            f=fills[t["symbol"],str(t["tradeId"])];effective=f["time"];time_differences+=int(effective!=t["time"])
        req(x["classification"] in ("CANDIDATE","UNASSIGNED"),"cash classification")
        cash_events.append((effective,x["classification"]+":"+x["candidateOrResidual"],amount))
    req(seen==set(income),"cash coverage")
    cash_events.sort();fs=sorted(fills.values(),key=lambda t:(t["time"],t["symbol"],int(t["id"])))
    intervals=defaultdict(list);interval_ids=set()
    for x in p["intervals"]:
        s=x["symbol"];label=x["owner"];keys=[(s,str(i)) for i in x["tradeIds"]]
        req(len(set(keys))==len(keys) and all(k in fills and k not in interval_ids for k in keys),"interval identity")
        interval_ids.update(keys)
        ts=sorted((fills[k] for k in keys),key=lambda t:(t["time"],int(t["id"])))
        req(min(t["time"] for t in ts)==x["start"] and max(t["time"] for t in ts)==x["end"] and all(owners.get((s,str(t["orderId"])))==label for t in ts),"interval evidence")
        q=c=F(0)
        for t in ts:q,c,_=apply(q,c,rational(t["qty"])*(1 if t["side"]=="BUY" else -1),rational(t["price"]))
        req(q==c==0,"closed candidate interval")
        intervals[s].append((x["start"],x["end"],label,ts))
    req(len(interval_ids)==180 and sum(map(len,intervals.values()))==77,"interval coverage")
    for ss in intervals.values():
        ss.sort(key=lambda x:x[0]);req(all(x[1]<=y[0] for x,y in zip(ss,ss[1:])),"interval overlap")
    anchor=read(root,"anchor-bridge-review-20261204/private-conditional-backward-review.json","540a37096aa40f6c7818fb7b67c697a070eae4762f9013239878e68cc04f0cb0")
    opening=rational(anchor["conditionalOpeningUSDT"])
    req(len(grid)==len(ref["points"])==grid_count,"grid count")
    fi=ci=0;positions=defaultdict(lambda:(F(0),F(0)));cash_state=defaultdict(F);counts=Counter();output=[];last=None;residual_delta_count=0
    for g,point in zip(grid,ref["points"]):
        time=g["time"];req(time==point["time"] and (last is None or time-last==step),"grid time")
        while fi<len(fs) and fs[fi]["time"]<time:
            t=fs[fi];s=t["symbol"];req(t["positionSide"]=="BOTH" and t["side"] in ("BUY","SELL"),"fill direction")
            q,c,_=apply(*positions[s],rational(t["qty"])*(1 if t["side"]=="BUY" else -1),rational(t["price"]));positions[s]=q,c;fi+=1
        while ci<len(cash_events) and cash_events[ci][0]<time:
            _,k,v=cash_events[ci];cash_state[k]+=v;ci+=1
        pos={s:(q,c) for s,(q,c) in positions.items() if q}
        req(set(pos)==set(g["symbols"]) and len(pos)==point["positionCount"],"position grid")
        mtm=defaultdict(F);unassigned_positions=0
        for s,(q,c) in pos.items():
            value=q*prices[time,s]-c
            matches=[x for x in intervals[s] if x[0]<time<=x[1]]
            label=None
            if len(matches)==1:
                _,_,candidate,ts=matches[0];iq=ic=F(0)
                for t in ts:
                    if t["time"]>=time:break
                    iq,ic,_=apply(iq,ic,rational(t["qty"])*(1 if t["side"]=="BUY" else -1),rational(t["price"]))
                if (iq,ic)==(q,c):label=candidate
            if label is None:
                mtm["UNASSIGNED:"+RES]+=value;counts["unassigned_position_pairs"]+=1;unassigned_positions+=1
            else:
                mtm["CANDIDATE:"+label]+=value;counts["candidate_position_pairs"]+=1
        cash_total=sum(cash_state.values(),F(0));u=sum(mtm.values(),F(0));eq=opening+cash_total+u
        req(opening+cash_total==rational(point["walletUSDT"]) and u==rational(point["unrealizedUSDT"]) and eq==rational(point["conditionalEquityUSDT"]),"account reconciliation")
        keys=set(cash_state)|set(mtm);net={k:cash_state.get(k,F(0))+mtm.get(k,F(0)) for k in keys}
        req(sum(net.values(),F(0))==eq-opening,"partition reconciliation")
        unresolved=sum((v for k,v in net.items() if k.startswith("UNASSIGNED:")),F(0))
        if output and unresolved!=rational(output[-1]["unassignedNetMtmUSDT"]):residual_delta_count+=1
        if unassigned_positions:counts["unassigned_open_points"]+=1
        if unresolved:counts["nonzero_unassigned_net_points"]+=1
        output.append({"time":time,"candidateAndResidualNetMtmUSDT":{k:str(v) for k,v in sorted(net.items())},"unassignedNetMtmUSDT":str(unresolved),"accountConditionalEquityUSDT":str(eq),"formalDdAdmissible":False})
        last=time
    req(counts["candidate_position_pairs"]+counts["unassigned_position_pairs"]==pair_count,"position pair conservation")
    summary={"gridPoints":len(output),"accountReconciledPoints":len(output),"positionMarkPairs":pair_count,"candidateIntervalFills":180,"cashRows":len(cash_events),"directIncomeEffectiveTimeDifferences":time_differences,"candidatePositionPairs":counts["candidate_position_pairs"],"unassignedPositionPairs":counts["unassigned_position_pairs"],"unassignedOpenPoints":counts["unassigned_open_points"],"nonzeroUnassignedNetPoints":counts["nonzero_unassigned_net_points"],"unassignedNetChangeIntervals":residual_delta_count,"historicalLabelMappingCertified":False,"formalOwnerVerified":False,"officialAccountObservation":False,"formalDdAdmissible":False,"ddCalculated":False,"orderAuthority":False}
    if resolution=="1m":
        prior=read(private_root,"conditional-mtm-partition.json",FIVE_MIN_PARTITION_SHA)
        req(prior["formalDdAdmissible"] is False and prior["markPin"]==MARK_PIN,"5m authority")
        common={x["time"]:x for x in output if x["time"]%300000==0}
        req(len(common)==len(prior["points"])==21979 and all(common.get(x["time"])==x for x in prior["points"]),"5m/1m candidate partition equality")
        summary["commonFiveMinutePartitionExact"]=len(common)
        summary["mappingBoundary"]=family_boundary(cash)
    return summary,{"schema":"gpt02-conditional-mtm-partition/v1","markPin":mark_pin,"cashSha256":CASH_SHA,"formalDdAdmissible":False,"orderAuthority":False,"points":output}
if __name__=="__main__":
    ap=argparse.ArgumentParser();ap.add_argument("--root",type=Path,required=True);ap.add_argument("--private-root",type=Path,required=True);ap.add_argument("--write",action="store_true");ap.add_argument("--resolution",choices=MARK_PROFILES,default="5m");args=ap.parse_args()
    summary,output=audit(args.root,args.private_root,args.resolution)
    if args.write:
        payload=(json.dumps(output,sort_keys=True,separators=(",",":"))+"\n").encode();dest=args.private_root.resolve()/("conditional-mtm-partition.json" if args.resolution=="5m" else "conditional-mtm-partition-1m.json")
        with dest.open("xb") as f:f.write(payload)
        summary["privateEvidenceSha256"]=hashlib.sha256(payload).hexdigest()
    print(json.dumps(summary,sort_keys=True))

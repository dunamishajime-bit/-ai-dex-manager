"""Audit existing immutable peer common-tape handoff, without replay or branch mutation."""
import json,gzip,hashlib,subprocess,collections,datetime as dt
from pathlib import Path
BASE="41a7674285f6db85714d7030beac9c7c458655ff"
G3="e3c0fdd53e23050dc2603256a2298ad21b8523d9"
G4="d1193efba16cb4ed5f286055afafdeba1ffd8aca"
P="docs/research/gpt03-data-infrastructure/"
O=Path("docs/research/stable4-dd30-gpt01")
H=3600000
START=1759276800000;END=1790812800000
def sha(b):return hashlib.sha256(b).hexdigest()
def blob(rev,p):return subprocess.check_output(["git","show",rev+":"+p])
def main():
    mraw=blob(G3,P+"common-synthetic-handoff/handoff-manifest.json");m=json.loads(mraw)
    araw=blob(G3,P+"synthetic-gpt01-gpt02-aligned-manifest.json");a=json.loads(araw)
    praw=blob(G3,P+"synthetic-common-prehistory-manifest.json");pre=json.loads(praw)
    assert m["baseSourceCommit"]==BASE and m["periodUtc"]==[START,END]
    assert m["commonManifestSha256"]==sha(araw) and m["prehistoryManifestSha256"]==sha(praw)
    assert not m["orderAuthority"] and not m["fullNativeBt"] and not m["sharedWalletComplete"]
    assert a["seed"]==m["seed"]==202611272401
    idxraw=blob(G3,P+"common-synthetic-handoff/"+m["candidateIndex"]["path"])
    assert sha(idxraw)==m["candidateIndex"]["sha256"] and len(idxraw)==m["candidateIndex"]["bytes"]
    idx=json.loads(gzip.decompress(idxraw))["rows"]
    assert len(idx)==m["candidateCount"]==6238
    assert len({(x["runner"],x["regime"],x["id"]) for x in idx})==len(idx)
    totals=collections.Counter()
    checks=[]
    for c in m["cases"]:
        reg=c["regime"];peer=next(x for x in a["caseEvidence"] if x["regime"]==reg)
        s=O/"synthetic"/(reg+"-202611272401")/"T02-summary.json"
        own=json.loads(s.read_bytes())
        scenario_file=Path("gpt01-synthetic-inputs")/(reg+"-202611272401")/"scenario.json"
        scenario_match=sha(scenario_file.read_bytes())==peer["peerScenarioSha256"] if scenario_file.exists() else None
        assert own["scenario"]["generatorSha256"]==a["generatorSha256"]
        assert peer["peerNumericExact"]==14
        assert scenario_match is not False
        verified=[]
        docs={}
        for f in c["files"]:
            raw=blob(G3,P+"common-synthetic-handoff/"+f["path"])
            assert sha(raw)==f["sha256"] and len(raw)==f["bytes"]
            docs["PENGU" if "PENGU" in f["path"] else "Q102"]=json.loads(gzip.decompress(raw))
            verified.append(f)
        receipts={}
        for runner,r in c["auditReceipts"].items():
            raw=blob(G3,P+r["path"]);assert sha(raw)==r["sha256"]
            x=json.loads(raw)
            assert x["commonManifestSha256"]==m["commonManifestSha256"]
            assert x["prehistoryManifestSha256"]==m["prehistoryManifestSha256"]
            assert x["candidateCount"]==c["candidateCounts"][runner]
            assert not x["orderAuthority"] and not x["fullNativeBt"]
            receipts[runner]={"path":P+r["path"],"sha256":sha(raw)}
        p=docs["PENGU"];q=docs["Q102"]
        assert len(p["decisions"])==8760 and len(p["models"])==c["candidateCounts"]["PENGU"]
        assert [x["decisionTs"] for x in p["decisions"]]==list(range(START+300000,END,H))
        qrows=[x for month in q["months"] for x in month["records"]]
        assert len(q["months"])==12 and [x["decisionTs"] for x in qrows]==list(range(START,END,H))
        qc=[x for x in qrows if x.get("signal",{}).get("side",0)!=0]
        assert len(qc)==c["candidateCounts"]["Q102"]
        assert all(x["signal"]["dataCutoffTs"]==x["decisionTs"]-H for x in qc)
        for runner,models in [("PENGU",p["models"]),("Q102",qc)]:
            rows=[x for x in idx if x["runner"]==runner and x["regime"]==reg]
            assert len(rows)==len(models)
            totals[runner]+=len(rows)
            if runner=="PENGU":
                originals={x["id"]:x for x in models}
                for x in rows:
                    y=originals[x["id"]]
                    assert x["symbol"]==y["review"]["symbol"] and x["side"]==y["review"]["side"]
                    assert x["requestedGrossResearch"]==y["review"]["gross"] and x["modeledStrictGross"]==1
                    assert x["entryPrice"]==y["entryPrice"]
                    assert x["exits"]==y["exits"]
            else:
                originals={str(x["decisionTs"]):x for x in models}
                for x in rows:
                    y=originals[x["id"]];s=y["signal"]
                    assert x["symbol"]==s["symbol"] and x["side"]==s["side"]
                    assert x["requestedGrossResearch"]==s["requestedGross"]
                    assert x["sourceCutoffTs"]==s["dataCutoffTs"]
        checks.append({"regime":reg,"candidateCounts":c["candidateCounts"],"decisionClocks":c["decisionClocks"],"nativeQ102ParityClocks":c["nativeQ102ParityClocks"],"peerV4R21NumericExactSymbols":peer["peerNumericExact"],"localScenarioSha256MatchesPeer":scenario_match,"files":verified,"receipts":receipts})
    assert sum(totals.values())==6238 and len(checks)==6
    # Verify peer integrated audit belongs to its immutable wallet artifact.
    wp="docs/research/STABLE4_T15_COMMON_SIX_BULL_WALLET_20261130.json"
    ap="docs/research/STABLE4_T15_COMMON_SIX_BULL_AUDIT_20261130.json"
    wraw=blob(G4,wp);auraw=blob(G4,ap);au=json.loads(auraw)
    assert sha(wraw)==au["reportSha256"]
    assert not au["fullSevenRunnerBt"] and not au["orderAuthority"]
    assert all(x["entryGrossBreaches"]==0 and x["afterObservedRunnerDD30"]==0 for x in au["arms"].values())
    assert len(au["arms"])==4
    probe=json.loads((O/"q102/T05-aster-public-history-probe.json").read_bytes())
    pairs=list(zip(probe["probes"][::2],probe["probes"][1::2]))
    assert len(pairs)==16
    assert all(a["symbol"]==b["symbol"] and a["startUtc"]==b["startUtc"] and a["rows"]==b["rows"] for a,b in pairs)
    supplement=sum(a["validInRange"] for a,b in pairs)
    assert supplement==2640
    missing=[{"symbol":a["symbol"],"startUtc":a["startUtc"],"endExclusiveUtc":a["endExclusiveUtc"],"invalid":a["invalid"]} for a,b in pairs if not a["validInRange"]]
    report={"schema":"gpt01-peer-handoff-acceptance/v1","sourceCommit":BASE,"gpt03Commit":G3,"gpt04Commit":G4,"periodUtc":[START,END],"commonManifestSha256":sha(araw),"prehistoryManifestSha256":sha(praw),"commonHandoffSha256":sha(mraw),"commonIndexSha256":sha(idxraw),"candidateTotals":dict(totals),"cases":checks,"peerBULLSixRunnerWallet":{"path":wp,"sha256":sha(wraw),"auditPath":ap,"auditSha256":sha(auraw),"arms":len(au["arms"]),"fullSevenRunnerBt":False},"asterPublicProbe":{"path":"q102/T05-aster-public-history-probe.json","sha256":sha((O/"q102/T05-aster-public-history-probe.json").read_bytes()),"matchedVersionPairs":16,"uniqueSupplementBars":supplement,"unavailableWindows":missing,"historicalReadyClocksUnchanged":942,"historicalBlockedClocksUnchanged":7818},"orderAuthority":False,"venueFillCertified":False,"fullNativeBt":False,"limits":["Existing peer evidence accepted by immutable Git blob checks; not rerun by GPT01. Common PENGU/Q102 candidate tapes supersede older non-common synthetic scenarios for integration, not historical sources.","Q102 screen plus sampled native/cache parity is not all-clock native replay; underlying shared-tape receipt checked, full raw array regeneration not performed.","Public H1 supplements do not resolve FET/LDO history or BTC invalid bar; source dates alone do not prove complete archival availability.","V52 remains excluded from peer six-runner BULL wallet. No full seven-runner result or live certification."]}
    (O/"handoff/peer-common-acceptance.json").write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8",newline="\n")
    print("PEER_ACCEPTANCE",dict(totals),len(checks),"supplement",supplement,"version_pairs",len(pairs))
if __name__=="__main__":main()

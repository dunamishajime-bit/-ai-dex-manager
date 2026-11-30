"""Read-only proof of original H48 fixed gross in archived model ledgers."""
import pathlib,csv,json,hashlib,subprocess,math
R=pathlib.Path(r"C:\tmp\disdex-bt-20251001-20261001")
DOC=pathlib.Path("docs/research/stable4-dd30-integration")
REF="f5b38a643c2a7f36eaee5d36835e2d8666299e0b"
NEW="41a7674285f6db85714d7030beac9c7c458655ff"
def sha(b):return hashlib.sha256(b).hexdigest()
def blob(ref,p):return subprocess.check_output(["git","show",ref+":"+p])
def main():
    paths=["config/disdexStable4Opportunity.ts","config/hypeZecLongRuntime.ts","lib/hype-zec-long-runner.ts","lib/hype-zec-long-sleeves.ts","lib/hype-stable4-opportunity-signal.ts"]
    src={p:blob(REF,p) for p in paths}
    for p,t in zip(paths,["gross: 1.0","DISDEX_STABLE4_OPPORTUNITY.hype.gross",'fixedGross: this.dependencies.runtime.signalMode === "STABLE4"',"input.fixedGross ? grossQuantity", "STABLE4_HYPE_H48R4_WSIG"]):
        assert t.encode() in src[p]
    native=blob(NEW,"lib/hype-h48-research-entry.ts")
    for value in ("0.004297852251518686","0.02047426596091347","0.026202553353817715"):
        assert value.encode() in src[paths[0]] and value.encode() in native
    owner=blob(NEW,"docs/production/stable4-dd30-h48-stop8-risk-owner-candidate-20261126.json")
    auth=json.loads(owner)
    assert auth["ownerGrossInstruction"]["scope"]=="GROSS_CAPS_ONLY" and auth["ownerGrossInstruction"]["approvedCaps"]["hypeGross"]==1.5 and not auth["ordersEnabled"]
    studies=[
      ("STABLE4_OPPORTUNITY_PROD_CAPS_20261114",1.,5,"*BPS_FILLS.csv"),
      ("STABLE4_GROSS425_V4DD30_HYPE15_STOP8_M5_RESEARCH_20261126",1.5,6,"*BPS_FILLS.csv"),
      ("STABLE4_GROSS425_STOP8_NO_CONCENTRATION_RUNNER_DD_ATTRIBUTION_20261126",1.5,6,"*BPS_FILLS.csv"),
      ("STABLE4_R26_CAPITAL_ALLOCATION_V3_RESEARCH_20261127",1.5,4,"R21_ONE_*BPS_FILLS.csv")]
    evidence=[]
    for name,gross,count,pattern in studies:
        d=R/name;files=sorted(d.glob(pattern));assert len(files)==2
        for f in files:
            raw=f.read_bytes()
            with f.open(encoding="utf-8-sig",newline="") as fp:rows=[x for x in csv.DictReader(fp) if x["strategy"]=="HYPE"]
            assert len(rows)==count
            selected=[]
            for r in rows:
                assert r["route"]=="HYPE_REDESIGN_CAUSAL_H48R4_WSIG"
                assert float(r["gross_x"])==gross and math.isclose(float(r["notional_jpy"])/float(r["entry_equity_jpy"]),gross,rel_tol=1e-12)
                selected.append({k:r[k] for k in ("trade_id","route","entry_utc","exit_utc","entry_equity_jpy","notional_jpy","gross_x","exit_model_reason","source_runtime_sha","model_class","signed_execution_verified")})
            evidence.append(dict(study=name,file=f.name,sha256=sha(raw),fixedResearchGross=gross,count=count,rows=selected))
    report=dict(schema="dd30-h48-fixed-gross-original-archive/v1",route="HYPE_REDESIGN_CAUSAL_H48R4_WSIG",legacyFixedGross=1.0,latestR21OneResearchGross=1.5,ownerApprovedCap=1.5,formalTargetGross=None,formalApprovalMissing=True,orderAuthority=False,legacySourceRef=REF,legacySourcePins={p:sha(b) for p,b in src.items()},nativeRef=NEW,nativeEntrySourceSha256=sha(native),ownerSourceSha256=sha(owner),allocationFormula="rawQty=targetGross*reconciledAccountEquityUsd/entryReferencePrice; venue floor/max/min filters and independent caps; signed DD required",studies=evidence,limits=["Old 1.0x is exact fixed quantity setting for same entry threshold lineage; old STOP/TP/priority semantics differ.","New 1.5x fixed sizing is verified in latest R21_ONE research ledgers, not inferred from cap. Owner instruction approves caps only. Formal source-bound sizing approval and signed MTM still absent.","Archived fills are modeled, not exchange fills. No runtime changes."])
    (DOC/"h48-fixed-gross-original-archive-20261130.json").write_text(json.dumps(report,indent=2)+"\n",encoding="utf8")
    print("H48_FIXED_RESEARCH_GROSS",[(z["study"],z["fixedResearchGross"],z["count"]) for z in evidence],flush=True)
if __name__=="__main__":main()

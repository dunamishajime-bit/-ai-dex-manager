"""Frozen source provenance audit, not a sizing engine or order authorization."""
import hashlib,json,subprocess,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
BASE="41a7674285f6db85714d7030beac9c7c458655ff"
def git(*args):return subprocess.check_output(["git",*args],cwd=ROOT)
def sha(b):return hashlib.sha256(b).hexdigest()
pins={}
def src(p):
    b=git("show",BASE+":"+p);pins[p]=sha(b);return b.decode()
co=src("lib/hype-h48-native-stop8-coordinator.ts")
risk=src("lib/hype-h48-allrunner-risk-precheck.ts")
shadow=src("scripts/disdex-hype-h48-native-shadow.ts")
legacy=src("scripts/disdex-hype-trend-live-runner.ts")
old=src("config/hypeZecLongRuntime.ts")
plan=json.loads(src("docs/production/stable4-dd30-h48-stop8-risk-owner-candidate-20261126.json"))
parity=src("docs/implementation/H48_NATIVE_PARITY_20261125.md")
assert "requestedQuantity?:number" in co and "ENTRY_QUANTITY_NOT_CERTIFIED" in co
assert "requestedHypeNotionalUsd:number" in risk
assert 'LIVE_NOT_IMPLEMENTED_OR_AUTHORIZED' in shadow and 'H48_SHADOW_GET_ONLY' in shadow
assert 'DISDEX_HYPE_ZEC_SIGNAL_MODE = "TREND"' in legacy and "hypeRiskPct" in old
assert plan["status"]=="DRAFT_NOT_AUTHORIZED" and plan["ordersEnabled"] is False
assert plan["ownerGrossInstruction"]["scope"]=="GROSS_CAPS_ONLY"
assert plan["ownerGrossInstruction"]["approvedCaps"]["hypeGross"]==1.5
assert not plan["ownerGrossInstruction"]["isOrderPermit"]
assert "different strategy with STOP/TP exits" in parity
grep=git("grep","-n","H48NativeStop8Coordinator",BASE,"--","lib","scripts").decode().splitlines()
assert len(grep)==1 and "export class H48NativeStop8Coordinator" in grep[0]
archive=Path(sys.argv[1]);raw=archive.read_bytes();a=raw.decode()
assert "HYPE fixed 1.5x sensitivity" in a and '"requested_gross":1.5' in a
out={"schema":"gpt02-hype-sizing-lineage-audit/v1","sourceSha":BASE,"sourcePins":pins,"archiveSha256":sha(raw),"sourceReferences":grep,"h48Cap":1.5,"capApprovalScope":"GROSS_CAPS_ONLY","archivedH48Sizing":"FIXED_1P5_SENSITIVITY","legacyTrendSizingNotH48":True,"nativeCoordinatorQuantitySuppliedExternally":True,"nativeRiskNotionalSuppliedSeparately":True,"nativeCoordinatorDirectReferencesInLibScripts":len(grep),"shadowRejectsLive":True,"exactH48ProductionSizingVerified":False,"signedMtmVerified":False,"orderAuthority":False,"adopted":False,"limits":["Search scope is the frozen repository lib/scripts direct class-name references, not every possible external adapter or deployed release.","Archived fixed 1.5x is a scenario and approved cap, not proof of exact quantity allocation. Legacy TREND is a different strategy.","Need a source-bound approved sizing specification and signed reconciled MTM, reference quote, normalized quantity and risk notional before claiming production parity. No policy or order changes."]}
with Path(sys.argv[2]).open("x",encoding="utf8",newline="\n") as f:json.dump(out,f,indent=2);f.write("\n")
print(json.dumps(out))

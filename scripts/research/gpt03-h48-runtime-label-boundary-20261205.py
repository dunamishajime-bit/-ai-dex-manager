"""Historical candidate label versus current DD namespace audit, not an allocation."""
import argparse
from collections import Counter
from pathlib import Path
import json, hashlib, subprocess

PIN = "f19205dc85919bafbc252a9430f184aed1c0669e"
OLD = "23ddd4b01fcff38cd10d4d4614221f93dc6b44e5"
def require(ok, reason):
    if not ok:
        raise ValueError(reason)
def read(p, digest):
    raw = p.read_bytes()
    require(hashlib.sha256(raw).hexdigest() == digest, "evidence SHA")
    return json.loads(raw)
def git_source(ref, p):
    return subprocess.check_output(["git", "show", ref + ":" + p])
def audit(root):
    paths = [
        "lib/disdex-runner-cumulative-dd.ts", "lib/v12-v4-peer-state-owners.ts",
        "lib/server/live-performance-analytics.ts", "lib/hp-operation-summary.ts",
        "scripts/disdex-pengu-dual-ls-v2-live-runner.ts",
        "config/stable4-dd30-runner-bundle-manifest.json",
    ]
    sources = {p:git_source(PIN,p) for p in paths}
    dd = sources[paths[0]].decode()
    require('["V4","Q102","PENGU","FET","IDLE","HYPE","V52"]' in dd, "DD namespace")
    require("MISSING_RUNNER_NET_MTM" in dd and "PROOF_OR_TIME_REPLAY" in dd, "DD boundary")
    peer = sources[paths[1]].decode()
    require('r.strategyId!=="V12_X1.00_ALL"' in peer and
            "Legacy V12 is intentionally stopped before V4 cutover" in peer and
            'retiredV12===true' in peer, "legacy V12 is separate")
    hp = sources[paths[3]].decode()
    require('["v12", "V4"]' in hp and '["pengu", "PENGU"]' in hp, "display family")
    analytics = sources[paths[2]].decode()
    require('upper.startsWith("V12")' in analytics and 'upper.includes("PENGU")' in analytics, "presentation grouping")
    pengu = sources[paths[4]].decode()
    require("PENGU_RECOVERY_V8_PROMOTION" in pengu and "PENGU_DUAL_LS_V2_FINAL" in pengu, "PENGU source family")
    manifest = json.loads(sources[paths[5]])
    scopes = sorted(x["runner"] for x in manifest["runners"])
    require(scopes == sorted(["FET_BRK48_RESIDUAL","IDLE_PRIORITY_SHORT","PENGU_V8","QUALITY102_CAUSAL_V1","V12_V4","V52"]), "scope set")
    raw = read(root/"aster-orders-recapture-20261204/reverse-entry-manual-review/private-review.json",
               "fc29b40b79fb62dc2cde6d7d3e08816f060739203525e43a834b73335837f1b9")
    owners = {(x["symbol"],str(x["orderId"])):x["candidateOwner"] for x in raw["owners"]}
    require(len(owners)==157 and len(raw["owners"])==157, "order labels")
    order_counts = Counter(owners.values())
    require(set(order_counts)=={"V12_X1.00_ALL","V12_V4","PENGU_DUAL_LS_V2_FINAL","PENGU_RECOVERY_V8","IDLE_PRIORITY_SHORT","FET_BRK48_RESIDUAL","V52"}, "label set")
    m = read(root/"aster-joined-recapture-20261204/linked-raw-manifest.json",
             "477e1c4d0606bd1fd03f4c10f178952bc824d820306dced0b84f0aecb4defb32")
    fills,seen,covered = Counter(),set(),set()
    for page in m["responses"]:
        if page["kind"]!="userTrades":continue
        for t in read(root/page["path"],page["sha256"]):
            k = t["symbol"],str(t["id"])
            require(k not in seen, "duplicate fill")
            seen.add(k)
            o = t["symbol"],str(t["orderId"])
            if o in owners:
                covered.add(o)
                fills[owners[o]] += 1
    require(len(seen)==193 and sum(fills.values())==185 and covered==set(owners), "coverage")
    diagnostic_families = {
        "V12_X1.00_ALL":("LEGACY_V12","SEPARATE_LEGACY_OWNER"),
        "V12_V4":("V4","CANDIDATE_SCOPE_ONLY"),
        "PENGU_DUAL_LS_V2_FINAL":("PENGU","CANDIDATE_FAMILY_ONLY"),
        "PENGU_RECOVERY_V8":("PENGU","CANDIDATE_SUBROUTE_ONLY"),
        "IDLE_PRIORITY_SHORT":("IDLE","CANDIDATE_SCOPE_ONLY"),
        "FET_BRK48_RESIDUAL":("FET","CANDIDATE_SCOPE_ONLY"),
        "V52":("V52","CANDIDATE_SCOPE_ONLY"),
    }
    rows = [{"historicalLabel":k,"candidateOrders":order_counts[k],"candidateFills":fills[k],
             "diagnosticFamily":diagnostic_families[k][0],"status":diagnostic_families[k][1],
             "formalMappingVerified":False} for k in sorted(order_counts)]
    mode_audit=[]
    for ref in (OLD,PIN):
        p = subprocess.run(["git","grep","-n","-E","positionSide/dual|setPositionMode|changePositionMode|dualSidePosition",ref,"--","lib","scripts","ops","app"],capture_output=True)
        require(p.returncode in (0,1),"source search")
        lines=p.stdout.decode().splitlines()
        client=git_source(ref,"lib/aster-v3-client.ts").decode()
        require('method: "GET", path: "/fapi/v3/positionSide/dual", signed: true' in client,"signed mode GET")
        import re
        mutation_hits=sum(bool(re.search(r"setPositionMode|changePositionMode|POST.{0,150}positionSide/dual|positionSide/dual.{0,150}POST",line,re.I)) for line in lines)
        require(mutation_hits==0,"mode mutation search hit")
        mode_audit.append({"ref":ref,"matchingLines":len(lines),"literalMutationHits":mutation_hits,
                           "signedGetModeMethodPresent":True,"searchSha256":hashlib.sha256(p.stdout).hexdigest()})
    return {"schema":"h48-gpt03-runtime-label-boundary/v1","masterRef":PIN,
            "sourceSha256":{p:hashlib.sha256(v).hexdigest() for p,v in sources.items()},
            "currentDdIds":["V4","Q102","PENGU","FET","IDLE","HYPE","V52"],
            "historicalLabels":rows,"historicalCandidateOrders":157,"historicalCandidateFills":185,
            "unassignedFills":8,"currentFamiliesWithCandidateEvidence":["V4","PENGU","FET","IDLE","V52"],
            "noCandidateLabelObserved":["Q102","HYPE"],
            "legacyV12ToV4ContinuityVerified":False,"historicalModeSourceSearch":mode_audit,
            "historicalModeVerified":False,"formalMappingVerified":False,"ownerCertified":False,
            "formalDdAdmissible":False,"ddCalculated":False,"orderAuthority":False,
            "limitations":["Presentation aliases do not certify owner, financial continuity or risk carryover.",
                           "Legacy V12 must not be silently merged into V4; independently reviewed migration evidence required.",
                           "Q102/HYPE lack candidate labels in this fixed partition; this does not establish zero historical PnL or inactivity.",
                           "Literal source search at two SHAs cannot prove that position mode never changed through other clients or deployments.",
                           "No monetary allocation, DD calculation or production state changes."]}
if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--root",type=Path,required=True)
    print(json.dumps(audit(p.parse_args().root.resolve()),sort_keys=True))

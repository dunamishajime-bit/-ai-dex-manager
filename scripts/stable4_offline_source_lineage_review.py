"""Offline-only source lineage evidence; cannot authorize release or orders."""
import ast
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FOLDER = "docs/research/stable4-source-lineage-20261129/"
OLD = "docs/production/STABLE4_DD30_INTEGRATED_SOURCE_MANIFEST_20261123.json"
GUARD = "scripts/ops/deploy/stable4_dd30_integrated_source_gate.py"
AUDIT_SHA = "5feacc27f3c7f3c010f92a76f2cba75dd8d6c27bc4a42040bd9c0028100dc7a3"

def sha(raw):
    return hashlib.sha256(raw).hexdigest()

def read(root, rel):
    p = root / rel
    if Path(rel).is_absolute() or ".." in Path(rel).parts or not p.is_file() or p.is_symlink() or not p.resolve().is_relative_to(root.resolve()):
        raise ValueError("UNSAFE_SOURCE_PATH:" + rel)
    return p.read_bytes()

def require(ok, reason):
    if not ok:
        raise ValueError(reason)

def tokens(raw):
    for node in ast.parse(raw).body:
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "REQUIRED_TOKENS" for t in node.targets):
            return ast.literal_eval(node.value)
    raise ValueError("MISSING_REQUIRED_TOKENS")

def verify(root=ROOT):
    audit_bytes = read(root, FOLDER + "source-lineage-audit.json")
    require(sha(audit_bytes) == AUDIT_SHA, "AUDIT_DIGEST_MISMATCH")
    a = json.loads(audit_bytes)
    require(a["status"] == "REVIEW_ONLY_NO_CERTIFICATE" and all(a[k] is False for k in ("productionEligible","orderAuthority","ownerApprovalVerified","rootCertificateIssued","formalGateExpectedPass")), "REVIEW_AUTHORITY_INVALID")
    old, old_guard = read(root, OLD), read(root, GUARD)
    expanded = read(root, FOLDER + "expanded-32-source-manifest.json")
    expanded_guard = read(root, FOLDER + "expanded-32-source-guard.py.txt")
    for raw, key in ((old,"historicalManifestExactSha256"),(old_guard,"historicalGateExactSha256"),(expanded,"expandedManifestExactSha256"),(expanded_guard,"expandedGateExactSha256")):
        require(sha(raw) == a[key], "ORIGINAL_EVIDENCE_MISMATCH:" + key)
    om, em = json.loads(old), json.loads(expanded)
    op, ep = om["sourceSha256"], em["sourceSha256"]
    ot, et = tokens(old_guard), tokens(expanded_guard)
    require(len(op)==23 and len(ep)==32 and set(op)==set(ot) and set(ep)==set(et) and set(op)<=set(ep), "PIN_SCOPE_INVALID")
    for doc in (om, em):
        require(all(doc.get(k) is False for k in ("liveOrderAuthority","productionInstalled","ownerApprovalVerified","formalCutoverComplete","oldC731FormalCutoverMayBeUsed")), "HISTORICAL_AUTHORITY_INVALID")
    rows = a["rows"]
    require(len(rows)==32 and set(r["path"] for r in rows)==set(ep), "AUDIT_SCOPE_INVALID")
    historical_changed, expanded_changed = [], []
    for r in rows:
        p = r["path"]
        raw = read(root, p)
        normalized = sha(raw.replace(b"\r\n", b"\n"))
        require(sha(raw)==r["currentExactSha256"] and normalized==r["currentNormalizedSha256"], "CANDIDATE_SOURCE_CHANGED:" + p)
        require(r["historicalPin"]==op.get(p) and r["expandedPin"]==ep[p], "AUDIT_PIN_MISMATCH:" + p)
        text = raw.decode("utf-8-sig")
        require(all(t in text for t in ot.get(p,[]) + et[p]), "SAFETY_TOKEN_MISSING:" + p)
        if p in op and normalized != op[p]:
            historical_changed.append(p)
        if normalized != ep[p]:
            expanded_changed.append(p)
    require(sorted(historical_changed)==sorted(a["historicalChanged"]) and sorted(expanded_changed)==sorted(a["expandedChanged"]) and sorted(set(ep)-set(op))==a["addedPaths"], "AUDIT_DRIFT_MISMATCH")
    require(bool(historical_changed), "HISTORICAL_GATE_MUST_NOT_BE_CONSIDERED_CURRENT")
    return {"status":"OFFLINE_REVIEW_ONLY","historicalCount":23,"expandedCount":32,"historicalDrift":len(historical_changed),"expandedDrift":len(expanded_changed),"orderAuthority":False,"productionEligible":False,"formalApproval":False}

if __name__ == "__main__":
    print(json.dumps(verify(),sort_keys=True))

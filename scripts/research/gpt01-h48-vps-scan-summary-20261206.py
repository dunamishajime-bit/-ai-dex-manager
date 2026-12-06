"""Summarize fixed, bounded VPS discovery captures without financial certification."""
import argparse
import base64
from collections import Counter
import hashlib
import json
from pathlib import Path

SUBDIR = "vps-financial-lineage-review-20261206"
PINS = {
    "private-vps-historical-structured-scan.json": "3038b9afb7ec5a3a6fef0a6d7aa662e394f102b72b65d64788b274128a681150",
    "private-vps-secondary-archive-scan.json": "eda5528bc6a230380fc77d7729ba2128e37dcec97ba05f9f62c04ee34e472d57",
    "private-vps-retention-archive-scan.json": "354fa3e5a07fe29ca2b3b38972a7ec783f0cffa418ca83efeec0e9a718ce4842",
    "private-vps-json-backup-suffix-scan.json": "32ae2672af2b580bc82378622daced36f96e2d5c95bc638747c0110654f4aade",
    "private-vps-archive-metadata-followup.json": "0b44b5adcbc5bf1524bdd9eb680c15e37139e65f095e27df2203fe7003050d29",
}
PAIR_ROOT = "/var/lib/disdex/deploy-backups/54ed0cd5c066c1b652008b3718c1b3bb5720081d-20260928T052000Z/"
PAIRS = {
    "v12-x1-all__runner": "f7a3e800826c34b0346465a8374caf2a47439ce60b6c12ec9e33c66d63169e30",
    "quality102-causal-v1__state": "72fdbe6065073940a13e05a4be6314859698ea2a92d6721f575e844e1a95a48c",
    "fet-brk48-residual__state": "852ceff72539f1d49caef56cd6c3e878fd3a7b054dd97a628e2689384108e6d5",
}
FINANCIAL_KEYS = {"netMtmPnlUsd", "realizedPnl", "unrealizedPnl", "cumulativePnl",
                  "totalRealizedPnl", "peak", "maximumDd", "currentDd", "maxDrawdown",
                  "maxDrawdownPct", "walletBalance", "accountEquityUsd", "equityUsd"}
MISSING_ORIGINAL = "8c25bd7daae376d4c75e570d70f5cc3a7a5154262c109c27800789bcd1593c10"


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def checked_json(raw, expected):
    require(digest(raw) == expected, "input digest mismatch")
    return json.loads(raw)


def financial_keys(value):
    keys, stack = set(), [value]
    while stack:
        v = stack.pop()
        if isinstance(v, dict):
            keys.update(set(v) & FINANCIAL_KEYS)
            stack.extend(v.values())
        elif isinstance(v, list):
            stack.extend(v)
    return sorted(keys)


def category(error):
    reason = error.get("reason", "")
    if reason in ("file_size_limit", "json_node_limit", "changed_during_read"):
        return reason
    return error.get("error", "OTHER")


def audit(root):
    root = root.resolve()
    repo = Path(__file__).resolve().parents[2]
    require(not root.is_relative_to(repo), "private inputs must remain outside repository")
    inputs = {}
    for name, pin in PINS.items():
        path = (root / SUBDIR / name).resolve()
        require(path.is_relative_to(root), "input path escape")
        inputs[name] = checked_json(path.read_bytes(), pin)
    source_bytes, scan_rows, all_candidates, extra_sources = {}, [], [], {}
    for name, data in inputs.items():
        if "sources" not in data:
            continue
        for pin, record in data["sources"].items():
            raw = base64.b64decode(record["rawBase64"], validate=True)
            require(digest(raw) == pin and len(raw) == record["bytes"], "captured source integrity")
            if pin in source_bytes:
                require(source_bytes[pin] == raw, "cross-capture source disagreement")
            source_bytes[pin] = raw
        for record in data.get("extraRaw", []):
            raw = base64.b64decode(record["rawBase64"], validate=True)
            require(digest(raw) == record["sha256"] and len(raw) == record["bytes"], "log capture integrity")
            extra_sources[record["sha256"]] = raw
        all_candidates.extend(data["candidates"])
        roots = data.get("roots", {})
        scan_rows.append({
            "capture": name, "sha256": PINS[name], "capturedAtMs": data["capturedAtMs"],
            "scope": roots,
            "parsedFilesystemRecords": sum(v.get("parsed", 0) for v in roots.values()),
            "parsedArchiveMembers": sum(v["parsed"] for v in data.get("archives", [])),
            "archiveMembersListed": sum(v["members"] for v in data.get("archives", [])),
            "candidateReferences": len(data["candidates"]),
            "uniqueCapturedSourcesInScan": len(data["sources"]),
            "candidateReferencesWithoutCapturedBytes": sum(c["sha256"] not in data["sources"] for c in data["candidates"]),
            "accountShapeCandidateReferences": sum(any(s["kind"] == "account_shape" for s in c["shapes"]) for c in data["candidates"]),
            "errorEvents": len(data["errors"]),
            "errorCategories": dict(Counter(category(x) for x in data["errors"])),
            "limitEvents": len(data["limits"]),
            "limitCategories": dict(Counter(x.get("reason", x.get("kind", "OTHER")) for x in data["limits"])),
        })
    pair_rows = []
    for name, pin in PAIRS.items():
        entries = []
        for suffix in ("before-migration", "formal-migration"):
            matches = [c for c in all_candidates if c.get("path") == PAIR_ROOT + name + "-" + suffix + ".json"]
            require(len(matches) == 1 and matches[0]["sha256"] == pin, "migration reference mismatch")
            entries.append(matches[0])
        require(pin in source_bytes, "migration bytes missing")
        obj = checked_json(source_bytes[pin], pin)
        keys = financial_keys(obj)
        require(not keys, "unexpected financial fields require new review")
        pair_rows.append({"stateLabel": name, "sourceSha256": pin, "capturedPathReferences": 2,
                          "beforeAndFormalNamedFilesSameBytes": True, "topLevelKeys": sorted(obj),
                          "knownFinancialKeysPresent": keys, "financialInheritanceVerified": False})
    metadata = inputs["private-vps-archive-metadata-followup.json"]
    archives = inputs["private-vps-retention-archive-scan.json"]["archives"]
    return {
        "schema": "h48-gpt01-vps-bounded-scan-review/v1", "status": "CAPTURE_INTEGRITY_VERIFIED_SCOPE_LIMITED",
        "capturePins": PINS, "scans": scan_rows,
        "uniqueCapturedStructuredSourcesAcrossScans": len(source_bytes),
        "uniqueExtraLogSources": len(extra_sources),
        "missingLegacyExportDigest": MISSING_ORIGINAL,
        "missingLegacyExportMatchesInCapturedSourceSet": int(MISSING_ORIGINAL in source_bytes or MISSING_ORIGINAL in extra_sources),
        "retentionArchives": [{k: v for k, v in a.items() if k != "path"} for a in archives],
        "migrationNamedPairs": pair_rows, "knownFinancialKeysChecked": sorted(FINANCIAL_KEYS),
        "legacyDdPathObservationAtMs": metadata["capturedAtMs"], "legacyDdPathObservations": metadata["legacyDdPaths"],
        "formalDdAdmissible": False, "historicalOpeningStateVerified": False,
        "financialInheritanceVerified": False, "ownerCertified": False, "orderAuthority": False,
        "limitations": [
            "Counts describe the fixed filters and captures, not every file on the VPS or every archive member.",
            "Errors, source capture caps, excluded symlinks, depth/size/node limits are reported, not converted into proof of absence.",
            "Error and limit counts are recorded events per scan; they are not asserted to be disjoint missing-file counts.",
            "A parsed JSON record or a matching field shape is not a validated account observation or an API transport original.",
            "Mixed log recovery and historical account comparisons are handled by the separate pinned anchor verifier.",
            "Archive member source hashes may repeat uncompressed files and are deduplicated by digest here.",
            "The word formal in a captured filename is not a certification; equal saved bytes do not establish an authorized financial migration.",
            "Missing financial fields are unknown, never zero; selected known-key absence does not prove no financial evidence exists elsewhere.",
            "Current absence of three expected legacy DD paths does not establish historical nonexistence.",
            "VPS acquisition provenance and historical completeness are not authenticated by these SHA256 checks alone.",
        ],
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(audit(args.root), sort_keys=True, indent=2, allow_nan=False))

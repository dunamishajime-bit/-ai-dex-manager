"""GPT02 read-only verification of the pinned archived H48 modeled fills."""
import csv
import hashlib
import json
import math
import pathlib
import subprocess
import sys

REF = "2f18e00f540c49173ab9330e1c69a6e7b32fe1f1"
def blob(ref, path):
    return subprocess.check_output(["git", "show", ref + ":" + path])
def sha(data):
    return hashlib.sha256(data).hexdigest()
def main(root):
    a = json.loads(blob(REF, "docs/research/stable4-dd30-integration/h48-fixed-gross-original-archive-20261130.json"))
    for path, digest in a["legacySourcePins"].items():
        assert sha(blob(a["legacySourceRef"], path)) == digest, path
    assert sha(blob(a["nativeRef"], "lib/hype-h48-research-entry.ts")) == a["nativeEntrySourceSha256"]
    owner = blob(a["nativeRef"], "docs/production/stable4-dd30-h48-stop8-risk-owner-candidate-20261126.json")
    assert sha(owner) == a["ownerSourceSha256"]
    o = json.loads(owner)
    assert o["ownerGrossInstruction"]["scope"] == "GROSS_CAPS_ONLY"
    assert o["ownerGrossInstruction"]["approvedCaps"]["hypeGross"] == 1.5 and not o["ordersEnabled"]
    assert a["formalTargetGross"] is None and not a["orderAuthority"]
    for study in a["studies"]:
        path = root / study["study"] / study["file"]
        assert sha(path.read_bytes()) == study["sha256"], path
        with path.open(encoding="utf-8-sig", newline="") as stream:
            rows = [r for r in csv.DictReader(stream) if r["strategy"] == "HYPE"]
        assert len(rows) == study["count"]
        for row in rows:
            assert row["route"] == a["route"] and float(row["gross_x"]) == study["fixedResearchGross"]
            assert math.isclose(float(row["notional_jpy"]) / float(row["entry_equity_jpy"]), study["fixedResearchGross"], rel_tol=1e-12)
            assert row["signed_execution_verified"] == "False"
        print("VERIFIED", study["study"], study["file"], len(rows), study["fixedResearchGross"])
    print("SOURCE_PINS_7_PASS; CSV_VERIFIED", len(a["studies"]), "/", len(a["studies"]))
if __name__ == "__main__":
    if len(sys.argv) != 2 or not __debug__:
        raise SystemExit("Usage: python script.py ARCHIVE_ROOT (without -O)")
    main(pathlib.Path(sys.argv[1]))

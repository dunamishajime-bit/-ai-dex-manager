"""Portable full saved-evidence intake, exact pinned Git blobs; no DD authority."""
import argparse
import json
import runpy
import tempfile
from pathlib import Path

HELPER = Path(__file__).with_name("gpt05-h48-mtm-intake-pinned-docs-20261205.py")
PEER = "04f69768a81a8d0e673ea76d74c739eddbd7cc15"
INDEX = "scripts/research/gpt01-h48-complete-evidence-index-20261205.py"
BASE_PIN = "fefa9b04a6d5d7020485e8a6a3a7299f5d9d04d7942b9ca1e1ebfde8cf62ffe8"

def require(ok, message):
    if not ok:
        raise ValueError(message)

def run(root):
    h = runpy.run_path(str(HELPER))
    blob, exact, base = h["blob"], h["exact_representation"], h["SCRIPT"]
    raw = blob(PEER, base)
    require(raw == blob(h["PEER"], base) == blob("HEAD", base), "base source drift")
    base_bytes, rep = exact(raw, BASE_PIN)
    ix = blob(PEER, INDEX)
    require(ix == blob("HEAD", INDEX), "index source drift")
    if root is not None:
        root = root.resolve()
        require(not root.is_relative_to(h["REPO"]), "private root inside checkout")
    with tempfile.TemporaryDirectory() as td:
        t = Path(td)
        (t / base).parent.mkdir(parents=True)
        (t / base).write_bytes(base_bytes)
        (t / INDEX).write_bytes(ix)
        peer = runpy.run_path(str(t / base))
        d = t / h["PREFIX"]
        d.mkdir(parents=True)
        counts = {}
        for name, pin in peer["DOC_PINS"].items():
            raw = blob(h["PEER"], h["PREFIX"] + name)
            require(raw == blob("HEAD", h["PREFIX"] + name), "document drift")
            value, kind = exact(raw, pin)
            (d / name).write_bytes(value)
            counts[kind] = counts.get(kind, 0) + 1
        require(counts == {"blob": 1, "CRLF": 9}, "document representations")
        index = runpy.run_path(str(t / INDEX))
        result = {"baseRepresentation": rep, "documentRepresentations": counts,
                  "fixtureTestsPassed": index["selftest"](), "formalDdAdmissible": False,
                  "orderAuthority": False, "resetAllowed": False}
        require(result["fixtureTestsPassed"] == 7, "fixture count")
        if root is not None:
            result["audit"] = index["audit"](root)
            a = result["audit"]
            require(a["responseReferences"] == 528 and a["uniqueSavedResponseFiles"] == 460
                    and all(a[k] is False for k in ("formalDdAdmissible", "ownerCertified", "orderAuthority", "resetAllowed")), "evidence index gate")
        return result

if __name__ == "__main__":
    p = argparse.ArgumentParser()
    modes = p.add_mutually_exclusive_group(required=True)
    modes.add_argument("--root", type=Path)
    modes.add_argument("--fixture-only", action="store_true")
    a = p.parse_args()
    print(json.dumps(run(a.root), sort_keys=True))

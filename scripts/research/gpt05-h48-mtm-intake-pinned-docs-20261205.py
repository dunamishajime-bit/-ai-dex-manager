"""Portable offline intake: exact peer document pins, never normalize private data."""
import argparse
import hashlib
import json
import runpy
import subprocess
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
PEER = "9ef561f8544c84f3339c3f15d02b22956140b6b8"
PREFIX = "docs/research/h48-gpt01-official-mtm-20261202/"
SCRIPT = "scripts/research/gpt01-h48-mtm-evidence-intake-20261205.py"

def blob(ref, path):
    return subprocess.check_output(["git", "show", ref + ":" + path], cwd=REPO)

def exact_representation(raw, pin):
    # A peer checkout pinned one LF and nine CRLF document representations.
    # Both representations are derived only from the fixed Git blob. The
    # original SHA256 must match exactly; never rewrite the evidence pin.
    if hashlib.sha256(raw).hexdigest() == pin:
        return raw, "blob"
    if b"\r" not in raw:
        crlf = raw.replace(b"\n", b"\r\n")
        if hashlib.sha256(crlf).hexdigest() == pin:
            return crlf, "CRLF"
    raise ValueError("no exact pinned document representation")

def run(root):
    if blob("HEAD", SCRIPT) != blob(PEER, SCRIPT):
        raise ValueError("peer script changed")
    script = REPO / SCRIPT
    source = blob(PEER, SCRIPT)
    if script.read_bytes().replace(b"\r\n", b"\n") != source:
        raise ValueError("local script differs from pinned source")
    peer = runpy.run_path(str(script))
    with tempfile.TemporaryDirectory() as td:
        d = Path(td)
        counts = {"blob": 0, "CRLF": 0}
        for name, pin in peer["DOC_PINS"].items():
            raw = blob(PEER, PREFIX + name)
            if blob("HEAD", PREFIX + name) != raw:
                raise ValueError("integrated document differs from peer")
            data, kind = exact_representation(raw, pin)
            (d / name).write_bytes(data)
            counts[kind] += 1
        if counts != {"blob": 1, "CRLF": 9}:
            raise ValueError("unexpected document representation counts")
        peer["audit"].__globals__["DOC"] = d
        result = {"fixtureTestsPassed": peer["selftest"](), "documentRepresentations": counts,
                  "formalDdAdmissible": False, "orderAuthority": False}
        if root is not None:
            result["audit"] = peer["audit"](root)
        return result

if __name__ == "__main__":
    p = argparse.ArgumentParser()
    modes = p.add_mutually_exclusive_group(required=True)
    modes.add_argument("--root", type=Path)
    modes.add_argument("--fixture-only", action="store_true")
    a = p.parse_args()
    print(json.dumps(run(a.root), sort_keys=True))

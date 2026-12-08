"""Build one inert release packet from the reviewed Git blobs.

The consumer must build new immutable releases from each attested base and
perform the existing signed Root preflight/activation. This does not patch a
running release, install systemd units, or issue any permit.
"""
import argparse
import hashlib
import io
import json
from pathlib import Path
import re
import subprocess
import tarfile

COMMON_BUDGET = (
    "lib/disdex-aster-global-rate-budget.ts",
    "lib/disdex-aster-rate-budget-policy.ts",
)
COMMON_CLIENT = COMMON_BUDGET + ("lib/aster-v3-client.ts", "lib/disdex-aster-shared-reads.ts")
TARGETS = {
    "v4": ("c23a63e8e89c9869869c42de1df0a90d9261b23b", ("V12_V4",), COMMON_CLIENT + (
        "lib/stable4-public-get-resilience.ts", "lib/v12-v4-live-candidate-builder.ts",
        "lib/v12-v4-runner-engine.ts", "lib/v12-v4-shared-reservations.ts", "lib/v12-v4-account-freshness.ts",
    )),
    "peers": ("faa64802b343fb8815f99293f9b4084c12cc9233",
              ("V52", "PENGU_V8", "QUALITY102_CAUSAL_V1", "FET_BRK48_RESIDUAL", "IDLE_PRIORITY_SHORT"),
              COMMON_CLIENT + (
                  "lib/stable4-public-get-resilience.ts", "lib/pengu-dual-ls-v2-market-data-provider.ts",
                  "lib/idle-priority-short-market-data.ts", "lib/fet-brk48-live-runner.ts",
                  "scripts/disdex_v13d_v11eq_stock_live_engine.py", "scripts/disdex_aster_shared_capacity.py",
              )),
    "hype": ("a8808a1f5b9295ca4bbb00d3fb16c4faefe89084", ("HYPE_TREND_LONG",), COMMON_CLIENT),
    "history": ("7688ed7c93a1918d8b44837339b7da5584a868f5", ("aster-trade-history-git-sync.service",),
                COMMON_BUDGET + ("lib/aster-v3-client.ts",)),
}
TIMER_FILES = (
    "aster-trade-history-git-sync.timer.d/50-aster-background-phase.conf",
    "aster-trade-history-git-sync.service.d/50-aster-background-priority.conf",
)
NEW_FILES = {"lib/disdex-aster-shared-reads.ts", "scripts/disdex_aster_shared_capacity.py"}
V4_FRESHNESS_PARENT = "f90ad0c6632cc9d79dacaecaa97418685eb0af16"
RUNNER_ENVIRONMENT = {
    "DISDEX_ASTER_SHARED_CLOSED_BARS_DIR": "/var/lib/disdex/shared/aster-confirmed-klines-v1",
    "DISDEX_ASTER_SAFETY_BUDGET_MEMBER": "true",
}


def git(*args):
    return subprocess.check_output(["git", *args], stderr=subprocess.PIPE)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def blob(revision, path):
    return git("show", f"{revision}:{path}")


def history_client(base_client):
    # The history release has a distinct signer, JSON decoder and retry
    # contract. Only carry its effective budget path through one request.
    changes = (
        (b"        while (true) {\n            try {\n                await waitForAsterGlobalRateSlot(",
         b"        while (true) {\n            let budgetPath: string | undefined;\n            try {\n                budgetPath = await waitForAsterGlobalRateSlot("),
        (b'                        const budgetPath = String(process.env.DISDEX_ASTER_GLOBAL_RATE_BUDGET_PATH || "").trim();\n', b""),
        (b'                    && !String(process.env.DISDEX_ASTER_GLOBAL_RATE_BUDGET_PATH || "").trim()',
         b"                    && !budgetPath"),
    )
    for before, after in changes:
        if base_client.count(before) != 1:
            raise ValueError("ASTER_BUNDLE_HISTORY_CLIENT_BASE_CHANGED")
        base_client = base_client.replace(before, after, 1)
    return base_client


def packet(revision):
    if not re.fullmatch(r"[a-f0-9]{40}", revision):
        raise ValueError("ASTER_BUNDLE_EXACT_SHA_REQUIRED")
    git("merge-base", "--is-ancestor", V4_FRESHNESS_PARENT, revision)
    files = {}
    manifest = {"schema": "disdex-aster-shared-capacity/v1", "sourceSha": revision,
                "changesOrderAuthority": False, "productionActivation": False,
                "requiresRootPreflight": True, "targets": {}, "timerDropIns": {},
                "defaults": {"closedCandleSharing": True, "historyStagger": True, "safetyReservation": False}}
    if b"V4_SIGNED_ACCOUNT_MAX_AGE_MS = 180_000" not in blob(revision, "lib/v12-v4-account-freshness.ts"):
        raise ValueError("ASTER_BUNDLE_V4_180_SECONDS_REQUIRED")
    for variant, (base, scopes, paths) in TARGETS.items():
        git("cat-file", "-e", base + "^{commit}")
        targets = {}
        for path in paths:
            original = None if path in NEW_FILES else blob(base, path)
            payload = (history_client(original) if variant == "history" and path == "lib/aster-v3-client.ts"
                       else blob(revision, path))
            previous = None if original is None else sha(original)
            if path in NEW_FILES and git("ls-tree", base, "--", path):
                raise ValueError("ASTER_BUNDLE_EXPECTED_NEW_PATH:" + path)
            key = f"targets/{variant}/{path}"
            targets[path] = {"previousSha256": previous, "candidateSha256": sha(payload), "member": key}
            files[key] = payload
        manifest["targets"][variant] = {
            "baseSha": base, "scopes": list(scopes), "files": targets,
            "additionalServiceEnvironment": RUNNER_ENVIRONMENT if variant != "history" else {},
        }
    for unit in TIMER_FILES:
        payload = blob(revision, "deploy/systemd/" + unit)
        key = "systemd/" + unit
        manifest["timerDropIns"][unit] = {"candidateSha256": sha(payload), "member": key}
        files[key] = payload
    files["manifest.json"] = (json.dumps(manifest, indent=2, sort_keys=True) + "\n").encode()
    return files


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--revision", required=True)
    parser.add_argument("--output", type=Path, required=True)
    options = parser.parse_args()
    files = packet(options.revision)
    with tarfile.open(options.output, mode="x") as archive:
        for name, data in sorted(files.items()):
            member = tarfile.TarInfo(name)
            member.mode = 0o444
            member.size = len(data)
            archive.addfile(member, io.BytesIO(data))
    print(json.dumps({"sourceSha": options.revision, "members": len(files),
                      "packetSha256": sha(options.output.read_bytes()), "ordersSent": 0}))


if __name__ == "__main__":
    main()

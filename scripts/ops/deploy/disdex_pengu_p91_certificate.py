"""Certificate-only Root publisher for the exact reviewed PENGU P91 runtime."""
import argparse
import base64
import json
import os
from pathlib import Path
import subprocess
import tempfile

import disdex_aster_capacity_lineage as lineage
import disdex_v4_scoped_renewal as system
from disdex_owner_approval import acquire_deployment_lock

gate = system.gate
SOURCE = "9bbe86cd37e13a6f97200e925363c388d0ccaa0e"
PREVIOUS = "090092c3db4f68b816b73f80384e89b0ef330752"
SCOPE = "PENGU_V8"
CONTRACT = "P91_BINANCE_H1_ASTER_CLOSED_M5_SHORT_V20_EXACT_PROTECTION"
CERT_SCHEMA = "disdex-pengu-p91-exact-source-exit/v1"
PLAN_SCHEMA = "disdex-pengu-p91-exact-source-publication/v1"
ROOT = Path("/etc/disdex/stable4/pengu-p91")
PRIVATE = system.boot.OPS / "pengu-p91-issuer"
PUBLIC_KEY = ROOT / "issuer-ed25519.pub"
PRIVATE_KEY = PRIVATE / "issuer-ed25519.key"
CERTIFICATE = ROOT / (SOURCE + ".exit-certificate.json")
RELEASE = gate.RELEASE_ROOT / SOURCE
SOURCE_FILES = {
    "lib/pengu-adopted-p91.ts",
    "lib/pengu-p91-exit-certificate.ts",
    "lib/pengu-p91-outbound-guard.ts",
    "lib/pengu-dual-ls-v2-portfolio-runner.ts",
    "scripts/disdex-pengu-dual-ls-v2-live-runner.ts",
    "tests/resident-stop-runner-integration.test.ts",
    "tests/pengu-p91-outbound-guard.test.ts",
}


def certificate_fields(proof_sha, now):
    gate.require(gate.SHA256_RE.fullmatch(proof_sha) and proof_sha != "0" * 64
                 and type(now) is int and now > 0, "P91_CERTIFICATE_INPUT_INVALID")
    payload = {
        "schema": CERT_SCHEMA, "contract": CONTRACT, "runtimeSha": SOURCE, "proofSha256": proof_sha,
        "issuedAt": now, "expiresAt": now + 7 * 86_400_000,
    }
    return payload, json.dumps(list(payload.values()), separators=(",", ":")).encode("utf-8")


def verify_plan(plan, stage):
    fields = {"schema", "scope", "runtimeSourceSha", "previousRuntimeSha", "contract", "killSwitchSha256",
              "runtimeCiRunId", "safetyCiRunId", "sourceSha256", "executorsSha256", "ordersEnabled"}
    gate.require(set(plan) == fields and plan["schema"] == PLAN_SCHEMA and plan["scope"] == SCOPE
                 and plan["runtimeSourceSha"] == SOURCE and plan["previousRuntimeSha"] == PREVIOUS
                 and plan["contract"] == CONTRACT and plan["killSwitchSha256"] == system.HOLD
                 and plan["ordersEnabled"] is False
                 and all(gate.RUN_ID_RE.fullmatch(str(plan[k])) for k in ("runtimeCiRunId", "safetyCiRunId")),
                 "P91_CERTIFICATE_PLAN_INVALID")
    gate.require(set(plan["sourceSha256"]) == SOURCE_FILES, "P91_CERTIFICATE_SOURCE_LIST_INCOMPLETE")
    for relative, digest in plan["sourceSha256"].items():
        path = RELEASE / relative
        gate.require(gate.SHA256_RE.fullmatch(digest) and
                     gate.sha256(system.immutable_bytes(path, release_digest=digest)) == digest, "P91_CERTIFICATE_SOURCE_CHANGED")
    executors = plan["executorsSha256"]
    gate.require(Path(__file__).name in executors and len(executors) <= 40, "P91_CERTIFICATE_EXECUTOR_LIST_INVALID")
    for name, digest in executors.items():
        gate.require(Path(name).name == name and gate.SHA256_RE.fullmatch(digest)
                     and gate.sha256(system.immutable_bytes(stage / name, 0o400)) == digest,
                     "P91_CERTIFICATE_EXECUTOR_CHANGED")


def production_baseline():
    _, boot_plan, states, *_ = system.snapshot()
    row = next(r for r in boot_plan["runners"] if r["scope"] == SCOPE)
    gate.require(row["sha"] == PREVIOUS and system.active(states[SCOPE]), "P91_CERTIFICATE_PREDECESSOR_CHANGED")
    gate.require(system.immutable_bytes(RELEASE / ".disdex-release-sha", release_digest=gate.sha256((SOURCE + "\n").encode())).decode("ascii").strip() == SOURCE,
                 "P91_CERTIFICATE_RUNTIME_NOT_STAGED")
    state = system.boot.run_state(row["unit"].replace(PREVIOUS, SOURCE))
    gate.require(state["MainPID"] == "0" and state["ActiveState"] in ("inactive", "failed"),
                 "P91_CERTIFICATE_CANDIDATE_ALREADY_RUNNING")
    system.flat_local_state()
    lineage.read_flat_pengu(PREVIOUS)
    witness = gate._safe_flat_get(system.RELEASE)
    return boot_plan, states, witness


def openssl(*args):
    result = subprocess.run(["/usr/bin/openssl", *map(str, args)], check=False,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=15)
    gate.require(result.returncode == 0, "P91_CERTIFICATE_SIGNER_FAILED")
    return result.stdout


def publish(proof_sha):
    gate.trusted_dir(PRIVATE.parent, 0o700)
    gate.trusted_dir(ROOT.parent)
    for directory, mode in ((PRIVATE, 0o700), (ROOT, 0o755)):
        directory.mkdir(mode=mode, exist_ok=True)
        gate.trusted_dir(directory, mode)
    gate.require(not CERTIFICATE.exists() and not CERTIFICATE.is_symlink(), "P91_CERTIFICATE_ALREADY_PRESENT")
    with tempfile.TemporaryDirectory(dir=PRIVATE, prefix="certificate.") as directory:
        working = Path(directory)
        if not PRIVATE_KEY.exists() and not PRIVATE_KEY.is_symlink():
            gate.require(not PUBLIC_KEY.exists() and not PUBLIC_KEY.is_symlink(), "P91_CERTIFICATE_KEY_PARTIAL")
            key_bytes = openssl("genpkey", "-algorithm", "ED25519")
            gate.install_exact(PRIVATE_KEY, key_bytes, 0o400)
        system.immutable_bytes(PRIVATE_KEY, 0o400)
        public = openssl("pkey", "-in", PRIVATE_KEY, "-pubout")
        if PUBLIC_KEY.exists() or PUBLIC_KEY.is_symlink():
            gate.require(system.immutable_bytes(PUBLIC_KEY, 0o444) == public, "P91_CERTIFICATE_PUBLIC_KEY_MISMATCH")
        else:
            gate.install_exact(PUBLIC_KEY, public, 0o444)
        payload, message = certificate_fields(proof_sha, gate._now_ms())
        data = working / "message"
        signature = working / "signature"
        data.write_bytes(message)
        signed = openssl("pkeyutl", "-sign", "-rawin", "-inkey", PRIVATE_KEY, "-in", data)
        gate.require(len(signed) == 64, "P91_CERTIFICATE_SIGNATURE_SIZE_INVALID")
        signature.write_bytes(signed)
        openssl("pkeyutl", "-verify", "-rawin", "-pubin", "-inkey", PUBLIC_KEY, "-in", data, "-sigfile", signature)
        gate.install_exact(CERTIFICATE, gate.canonical({**payload, "signature": base64.b64encode(signed).decode("ascii")}), 0o444)
    return payload["expiresAt"]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("candidate")
    parser.add_argument("run")
    parser.add_argument("ci")
    parser.add_argument("campaign")
    parser.add_argument("mode", choices=("preflight", "publish"))
    args = parser.parse_args()
    gate.require(os.geteuid() == 0 and gate.SHA_RE.fullmatch(args.candidate) and gate.RUN_ID_RE.fullmatch(args.run)
                 and gate.RUN_ID_RE.fullmatch(args.ci) and gate.SHA256_RE.fullmatch(args.campaign),
                 "P91_CERTIFICATE_ARGUMENTS_INVALID")
    stage = Path(__file__).resolve().parent
    gate.trusted_dir(stage, 0o700)
    raw = system.immutable_bytes(stage / "plan.json", 0o400)
    verify_plan(json.loads(raw), stage)
    plan_hash = gate.sha256(raw)
    with os.fdopen(os.open(system.boot.OPS / "deployment-execution.lock", os.O_RDONLY | os.O_NOFOLLOW), "rb") as lock:
        acquire_deployment_lock(lock.fileno())
        if args.mode == "preflight":
            _, _, venue = production_baseline()
            system.emit("P91_CERTIFICATE_PREFLIGHT_PASS", sourceSha=SOURCE, signedFlat=venue, **system.COUNTERS)
            return
        with system.renewal_lease(args.run) as lease:
            boot_plan, states, venue = production_baseline()
            lease.assert_held()
            system.emit("P91_CERTIFICATE_READY_FOR_SIGNATURE", sourceSha=SOURCE, ordersEnabled=False)
            system.authorize(system.read_token(), args.candidate, args.run, args.ci, args.campaign, plan_hash,
                             consume=True, orders_enabled=False)
            lease.assert_held()
            gate.require(0 <= gate._now_ms() - venue["observedAt"] <= 120_000
                         and system.gate._read_hold_for_source(system.SOURCE)[2] == system.HOLD
                         and system.boot.verify_units(boot_plan) == states, "P91_CERTIFICATE_BASELINE_CHANGED")
            expiry = publish(plan_hash)
            system.emit("P91_CERTIFICATE_PUBLISHED", sourceSha=SOURCE, planSha256=plan_hash,
                        expiresAt=expiry, ordersEnabled=False, **system.COUNTERS)


if __name__ == "__main__":
    main()

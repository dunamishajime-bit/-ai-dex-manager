"""Use the approved runner state migrators after signed flat reconciliation."""
import json
from pathlib import Path
import subprocess

from disdex_aster_capacity_config_packet import immutable_bytes
from disdex_aster_capacity_recovery_files import read_known_file
import disdex_runner_scoped_order_enable as gate


Q102_STATE = Path("/var/lib/disdex/quality102-causal-v1/state.json")
Q102_MIGRATOR = "scripts/disdex-quality102-causal-v1-state-migrate.ts"
Q102_MIGRATOR_SHA = "b8fbca24452eba0c63cfde67d33cb22a142794bf3028d069ab98a83168adae9f"
V4_STATE = Path("/var/lib/disdex/v12-v4/orders.json")


PENGU_STATE = Path("/var/lib/disdex/pengu-dual-ls-v2/runner-live.json")


P91_PROTECTION_MODULE = "lib/pengu-p91-exit-certificate.ts"
P91_PROTECTION_MODULE_SHA = "bce3bfd06661b8ec2c3104321e662f9bd30086a5894ca04cd0399cd33f6164a8"


def verify_pengu_p91_protection(source, proof_sha):
    gate.require(source == gate.P91_GUARD_RUNTIME and gate.SHA256_RE.fullmatch(proof_sha),
                 "CAPACITY_P91_PROTECTION_IDENTITY_INVALID")
    release = gate.RELEASE_ROOT / source
    immutable_bytes(release / P91_PROTECTION_MODULE, release_digest=P91_PROTECTION_MODULE_SHA)
    runner = gate._validate_tsx_runtime_for_release(
        release=release, tsx=release / "node_modules/.bin/tsx", allow_bundle_gid_normalization=True)
    code = (
        "import { readPenguP91ExitEvidence } from './lib/pengu-p91-exit-certificate.ts';"
        "async function main(){"
        "const proof=await readPenguP91ExitEvidence(process.argv[1]);"
        "if(!proof||proof.proofSha256!==process.argv[2]||proof.expiresAt-Date.now()<=600000)"
        "throw Error('P91_EVIDENCE_INVALID');"
        "console.log('P91_EVIDENCE_PASS');} main();"
    )
    verified = subprocess.run([str(runner), "--eval", code, source, proof_sha], cwd=release,
                              capture_output=True, timeout=25)
    gate.require(verified.returncode == 0 and verified.stdout.strip() == b"P91_EVIDENCE_PASS",
                 "CAPACITY_P91_NATIVE_PROTECTION_UNVERIFIED")


def read_flat_pengu(previous):
    metadata, raw = read_known_file(PENGU_STATE, 1000)
    gate.require(raw is not None and metadata["uid"] == metadata["gid"] == 1000,
                 "CAPACITY_PENGU_STATE_UNTRUSTED")
    value = json.loads(raw)
    expected_sources = previous if isinstance(previous, tuple) else (previous,)
    gate.require(value.get("runtimeCommitSha") in expected_sources and value.get("mode") == "LIVE"
                 and value.get("version") == 2 and value.get("strategyId") == "PENGU_DUAL_LS_V2_FINAL"
                 and value.get("pending") is None and value.get("position") is None
                 and isinstance(value.get("riskOverlay"), dict) and value["riskOverlay"],
                 "CAPACITY_PENGU_PREDECESSOR_NOT_FLAT")
    return value, raw


def read_flat_q102(previous):
    _, raw = read_known_file(Q102_STATE, 1000)
    gate.require(raw is not None, "CAPACITY_Q102_STATE_MISSING")
    value = json.loads(raw)
    gate.require(value.get("runtimeCommitSha") == previous and value.get("mode") == "LIVE"
                 and value.get("pending") is None and value.get("position") is None,
                 "CAPACITY_Q102_PREDECESSOR_NOT_FLAT")
    return value, raw


def migrate_q102(previous, successor, backup):
    allowed = {(gate.BUNDLE_SOURCE_SHA, gate.CAPACITY_V52_SOURCE_SHA),
               (gate.CAPACITY_V52_SOURCE_SHA, gate.GUARD_PEER_SOURCE_SHA)}
    gate.require((previous, successor) in allowed, "CAPACITY_Q102_LINEAGE_NOT_APPROVED")
    return _migrate_flat_q102(previous, successor, backup)


def _migrate_flat_q102(previous, successor, backup):
    """Run the same lossless migrator after the caller has authorized its exact lineage."""
    before, raw = read_flat_q102(previous)
    release = gate.RELEASE_ROOT / successor
    program = release / Q102_MIGRATOR
    immutable_bytes(program, release_digest=Q102_MIGRATOR_SHA)
    tsx = gate._validate_tsx_runtime_for_release(release=release, tsx=release / "node_modules/.bin/tsx")
    completed = subprocess.run([str(tsx), str(program), "--state-path", str(Q102_STATE),
                                "--from-sha", previous, "--to-sha", successor, "--backup-path", str(backup)],
                               cwd=release, capture_output=True, timeout=55)
    gate.require(completed.returncode == 0, "CAPACITY_Q102_MIGRATOR_FAILED")
    result = json.loads(completed.stdout.splitlines()[-1])
    gate.require(result.get("status") == "QUALITY102_STATE_MIGRATION_PASS"
                 and result.get("fromRuntimeSha") == previous and result.get("toRuntimeSha") == successor
                 and result.get("positionPresent") is result.get("pendingPresent") is False
                 and result.get("ordersSent") == result.get("positionChangesSent") == 0,
                 "CAPACITY_Q102_MIGRATION_RECEIPT_INVALID")
    _, written = read_known_file(Q102_STATE, 1000)
    _, saved = read_known_file(backup, 1000)
    expected = {**before, "runtimeCommitSha": successor}
    if before.get("initialDaemonReconciliation"):
        expected["initialDaemonReconciliation"] = {
            **before["initialDaemonReconciliation"], "runtimeCommitSha": successor,
        }
    gate.require(written is not None and json.loads(written) == expected and saved == raw,
                 "CAPACITY_Q102_LINEAGE_HISTORY_CHANGED")
    return result


def verify_shared_predecessors(previous, targets):
    old = {row["scope"]: row["sha"] for row in previous["runners"]}
    next_v4, _ = targets["V12_V4"]
    next_peer, _ = targets["QUALITY102_CAUSAL_V1"]
    gate.require(next_peer == gate.CAPACITY_V52_SOURCE_SHA
                 and targets["FET_BRK48_RESIDUAL"][0] == targets["IDLE_PRIORITY_SHORT"][0] == next_peer,
                 "CAPACITY_SHARED_LINEAGE_SCOPE_INVALID")
    _, v4_raw = read_known_file(V4_STATE, 1000)
    _, fet_raw = read_known_file(gate.FET_STATE_PATH, 1000)
    gate.require(v4_raw is not None and fet_raw is not None, "CAPACITY_SHARED_LINEAGE_STATE_MISSING")
    v4, fet = map(json.loads, (v4_raw, fet_raw))
    gate.require(v4.get("schema") == 2 and v4.get("releaseSha") == old["V12_V4"]
                 and not (v4.get("state") or {}).get("executionReview"),
                 "CAPACITY_SHARED_LINEAGE_PREDECESSOR_CHANGED")
    gate._validate_flat_fet_state_for_lineage(fet, from_sha=old["FET_BRK48_RESIDUAL"], to_sha=next_peer)
    gate._read_idle_flat_lineage(next_peer)
    gate._read_idle_flat_lineage(next_peer, residual=True)
    read_flat_q102(old["QUALITY102_CAUSAL_V1"])
    immutable_bytes(gate.RELEASE_ROOT / next_peer / Q102_MIGRATOR, release_digest=Q102_MIGRATOR_SHA)
    return old, next_v4, next_peer


def migrate_shared_lineage(previous, targets, private_directory, signed_flat):
    """Run only with both cohorts stopped and the exact state rollback snapshot sealed."""
    old, next_v4, next_peer = verify_shared_predecessors(previous, targets)
    venue = signed_flat()
    gate.require(venue.get("positions") == venue.get("orders") == 0 and type(venue.get("observedAt")) is int
                 and 0 <= gate._now_ms() - venue["observedAt"] <= 120_000,
                 "CAPACITY_LINEAGE_REQUIRES_SIGNED_FLAT")
    # V4's native migrator owns and rechecks the account lease itself. The
    # other unchanged native migrators only change flat local state.
    proofs = [gate._migrate_v4_execution_lineage_if_needed(source_sha=next_v4, venue=venue)]
    venue = signed_flat()
    proofs.extend([
        gate._migrate_flat_fet_state_if_needed(source_sha=next_peer, venue=venue,
                                              backup_path=private_directory / "fet-before.json"),
        gate._migrate_idle_execution_lineage(source_sha=next_peer, venue=venue,
                                             backup_path=private_directory / "idle-before.json"),
        gate._migrate_idle_execution_lineage(source_sha=next_peer, venue=venue, residual=True,
                                             backup_path=private_directory / "idle-residual-before.json"),
        migrate_q102(old["QUALITY102_CAUSAL_V1"], next_peer, private_directory / "quality102-before.json"),
    ])
    return [row["status"] for row in proofs]

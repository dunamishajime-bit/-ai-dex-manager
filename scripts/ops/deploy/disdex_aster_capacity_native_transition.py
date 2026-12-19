"""Transfer the certified V4 artifacts and the flat H48 research state."""
import copy
import json
import stat
from pathlib import Path
import subprocess

from disdex_aster_capacity_config_packet import immutable_bytes
from disdex_aster_capacity_recovery_files import read_known_file, restore_one
import disdex_runner_scoped_order_enable as gate


V4 = "63e4c01df16e127647a73c8f11e20a4729bfd39c"
V4_BUDGET_REPAIR = "5cfbf0fbc28879b6d53b8c3b51e5d8b8276bda0f"
V4_LOCK_SHORTENED = "4c0da1a0705660d43028fbeb7575b1e9564dae6f"
V4_GUARD_RECOVERY = "feb2a1de035ec3f504049398876c28ccef6136f4"
V4_DD_REJECTION_REPAIR = "c46ce929d783651357a63d60422bde49a42926a9"
V4_Q102_CONFIRMED_STOP_WAIT = "3fd9e3e3016354facec69da6e8aa6bda0880889c"
V4_Q102_HELD_FRESHNESS = "c2ba5e184b37fb191dda508ca64a27b815f8dd49"
V4_Q102_QUOTE_WAIT = "802717a8986f9207257d8b724539c55c07e499e9"
V4_H48_CERTIFICATE_RETRY = "df6aee89bf0243cef89ee741a53858129a9647ec"
V4_BUDGET_PRIORITY_RECOVERY = "0d63db5d3bb1b39bbdaf29d00a0f7e921a6e408d"
V4_PEER_REVIEW_RECOVERY = "9a9987e6c855a942212d82c1f5715346da8efb9a"
V4_API_WAIT_REDUCTION = "8d871a78f3c1632678d833653d3d91b9283b8ce2"
V4_IDLE_STALE_RECOVERY = "e827bea3f1865967e3871e321a4c3c6b4e60cf37"
V4_ENTRY_HOLD_RECOVERY = "19a179afc7a882acf0d5fa12cf296520682a03bb"
V4_ENTRY_ROUNDTRIP_RECOVERY = "24d3bd0ccc739e02a01a1e9c1794aed7f77c1572"
HYPE = "6d10d5f20fa0c0f1c018d2157cea6543be016506"
OLD_HYPE = "a8808a1f5b9295ca4bbb00d3fb16c4faefe89084"
EVIDENCE = Path("/etc/disdex/v12-v4-evidence")


def v4_public_paths(source):
    gate.require(source in {V4, V4_BUDGET_REPAIR, V4_LOCK_SHORTENED, V4_GUARD_RECOVERY, V4_DD_REJECTION_REPAIR,
                            V4_Q102_CONFIRMED_STOP_WAIT, V4_Q102_HELD_FRESHNESS,
                            V4_Q102_QUOTE_WAIT, V4_H48_CERTIFICATE_RETRY, V4_BUDGET_PRIORITY_RECOVERY,
                            V4_PEER_REVIEW_RECOVERY, V4_API_WAIT_REDUCTION, V4_IDLE_STALE_RECOVERY,
                            V4_ENTRY_HOLD_RECOVERY, V4_ENTRY_ROUNDTRIP_RECOVERY},
                 "CAPACITY_V4_AUTHORITY_SOURCE_INVALID")
    return {
        "routeSourceParity": EVIDENCE / "route-source-parity.json",
        "v4ExecutionTests": EVIDENCE / "v4-execution-tests.json",
        "establishedAsterOrders": EVIDENCE / "established-aster-orders.json",
        "signedAsterAccount": EVIDENCE / "signed-aster-account.json",
        "sharedRiskAndPeers": EVIDENCE / "shared-risk-and-peers.json",
        "refreshCommit": EVIDENCE / "refresh-commit.json",
        "refreshLease": Path("/var/lib/disdex/unified-deploy/refresh-leases/v4") / (source + ".json"),
        "time37": Path("/etc/disdex/v12-v4-time-stop-approvals") / (source + ".json"),
        "certificate": Path("/etc/disdex/v12-v4-production-certification.json"),
    }


def verify_v4_destination_parent(path):
    """Preserve the established root-writer/deploy-reader evidence boundary."""
    if path != EVIDENCE:
        gate.trusted_dir(path)
        return
    meta = path.lstat()
    gate.require(stat.S_ISDIR(meta.st_mode) and not path.is_symlink() and path.resolve() == path
                 and meta.st_uid == 0 and meta.st_gid in (0, 1000)
                 and stat.S_IMODE(meta.st_mode) == 0o750,
                 "CAPACITY_V4_EVIDENCE_DIRECTORY_UNTRUSTED")


def verify_v4_destination_parents(source=V4):
    for parent in {path.parent for path in v4_public_paths(source).values()}:
        verify_v4_destination_parent(parent)


def publish_v4_documents(directory, hashes, *, source=V4):
    """The caller has quiesced the predecessor and sealed the original files."""
    paths = v4_public_paths(source)
    gate.require(paths.keys() == hashes.keys(), "CAPACITY_V4_AUTHORITY_SET_CHANGED")
    docs = {name: immutable_bytes(directory / (name + ".json"), 0o400) for name in paths}
    gate.require(all(gate.sha256(raw) == hashes[name] for name, raw in docs.items()),
                 "CAPACITY_V4_AUTHORITY_HASH_CHANGED")
    verify_v4_destination_parents(source)
    for name, destination in paths.items():
        metadata = {"uid": 0, "gid": 0 if name in {"certificate", "time37", "refreshLease"} else 1000,
                    "mode": 0o600 if name == "refreshLease" else 0o644 if name in {"certificate", "time37"} else 0o640}
        restore_one(destination, docs[name], metadata)
        observed, raw = read_known_file(destination, 1000)
        gate.require(raw == docs[name] and all(observed[k] == v for k, v in metadata.items()),
                     "CAPACITY_V4_AUTHORITY_READBACK_FAILED")


def rebind_hype_journal(value, previous, target):
    gate.require(previous == OLD_HYPE and target == HYPE, "CAPACITY_HYPE_LINEAGE_NOT_APPROVED")
    keys = {"schema", "sourceSha", "revision", "mode", "research", "pending", "position", "reviewReason"}
    gate.require(isinstance(value, dict) and value.keys() == keys
                 and value.get("schema") == "disdex-h48-native-execution-journal/v1"
                 and value.get("sourceSha") == previous and value.get("mode") == "FLAT"
                 and all(value.get(k) is None for k in ("pending", "position", "reviewReason"))
                 and type(value.get("revision")) is int and value["revision"] >= 0,
                 "CAPACITY_HYPE_JOURNAL_NOT_FLAT")
    research = value.get("research")
    gate.require(isinstance(research, dict) and research.get("sourceSha") == previous,
                 "CAPACITY_HYPE_RESEARCH_LINEAGE_INVALID")
    target_state = copy.deepcopy(value)
    target_state["sourceSha"] = target
    target_state["research"]["sourceSha"] = target
    return target_state


def migrate_hype_journal():
    state = Path("/var/lib/disdex/hype-h48/live")
    before_meta, original = read_known_file(state / OLD_HYPE / "journal.json", 1000)
    gate.require(original is not None, "CAPACITY_HYPE_JOURNAL_MISSING")
    expected = rebind_hype_journal(json.loads(original), OLD_HYPE, HYPE)
    target = state / HYPE / "journal.json"
    gate.require(not target.exists() and not target.is_symlink(), "CAPACITY_HYPE_TARGET_JOURNAL_EXISTS")
    release = gate.RELEASE_ROOT / HYPE
    tsx = gate._validate_tsx_runtime_for_release(release=release, tsx=release / "node_modules/.bin/tsx")
    program = (
        "import { validateH48ExecutionJournal } from './lib/hype-h48-execution-journal.ts';"
        "async function main(){let s='';for await(const c of process.stdin)s+=c;"
        "validateH48ExecutionJournal(JSON.parse(s),'" + HYPE + "');console.log('H48_JOURNAL_VALID');}main();"
    )
    checked = subprocess.run([str(tsx), "--eval", program], input=gate.canonical(expected), cwd=release,
                             capture_output=True, timeout=20)
    gate.require(checked.returncode == 0 and checked.stdout.strip() == b"H48_JOURNAL_VALID",
                 "CAPACITY_HYPE_NATIVE_JOURNAL_INVALID")
    gate.require(target.parent.is_dir() and not target.parent.is_symlink(), "CAPACITY_HYPE_STATE_DIRECTORY_INVALID")
    restore_one(target, gate.canonical(expected), {k: before_meta[k] for k in ("uid", "gid", "mode")})
    gate.require(read_known_file(target, 1000)[1] == gate.canonical(expected),
                 "CAPACITY_HYPE_JOURNAL_READBACK_FAILED")

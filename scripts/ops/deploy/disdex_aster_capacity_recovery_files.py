"""Persist verified pre-cutover bytes for the stopped Runner cohort."""
import json
import os
from pathlib import Path
import stat
import tempfile

from disdex_aster_capacity_config_packet import sync_directory
import disdex_runner_scoped_order_enable as gate


MAX_BYTES = 64_000_000
install_exact = gate.install_exact


def read_known_file(path, deploy_uid):
    gate.require(path.is_absolute() and path.resolve() == path, "CAPACITY_RECOVERY_TARGET_UNTRUSTED")
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return None, None
    with os.fdopen(fd, "rb") as stream:
        meta = os.fstat(stream.fileno())
        gate.require(stat.S_ISREG(meta.st_mode) and meta.st_uid in (0, deploy_uid)
                     and not meta.st_mode & 0o022 and 0 <= meta.st_size <= MAX_BYTES,
                     "CAPACITY_RECOVERY_TARGET_UNTRUSTED")
        raw = stream.read(MAX_BYTES + 1)
    gate.require(len(raw) == meta.st_size, "CAPACITY_RECOVERY_TARGET_CHANGED")
    return {
        "sha256": gate.sha256(raw), "uid": meta.st_uid, "gid": meta.st_gid, "mode": stat.S_IMODE(meta.st_mode),
    }, raw


def fingerprints(paths, deploy_uid):
    return {path: read_known_file(path, deploy_uid)[0] for path in paths}


def capture_known_files(destination, paths, deploy_uid):
    gate.trusted_dir(destination.parent, 0o700)
    gate.require(destination.parent.resolve() == destination.parent and len(set(paths)) == len(paths),
                 "CAPACITY_RECOVERY_INVENTORY_INVALID")
    copies = [read_known_file(path, deploy_uid) for path in paths]
    destination.mkdir(mode=0o700)
    gate.trusted_dir(destination, 0o700)
    rows = []
    for index, (path, (metadata, content)) in enumerate(zip(paths, copies, strict=True)):
        rows.append({"path": path.as_posix(), "previous": metadata})
        if content is not None:
            install_exact(destination / f"{index:03d}.bin", content, mode=0o400)
    manifest = gate.canonical({"schema": "disdex-aster-capacity-rollback/v1", "files": rows})
    install_exact(destination / "manifest.json", manifest, mode=0o400)
    sync_directory(destination)
    sync_directory(destination.parent)
    return gate.sha256(manifest)


def restore_metadata(fd, uid, gid, mode):
    os.fchown(fd, uid, gid)
    os.fchmod(fd, mode)


def restore_one(path, raw, previous):
    fd, name = tempfile.mkstemp(prefix=".capacity-restore-", dir=path.parent)
    temporary = Path(name)
    try:
        with os.fdopen(fd, "wb") as stream:
            restore_metadata(stream.fileno(), previous["uid"], previous["gid"], previous["mode"])
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        sync_directory(path.parent)
    finally:
        temporary.unlink(missing_ok=True)


def restore_known_files(snapshot, paths, manifest_digest, expected_current, deploy_uid):
    """Restore only a verified snapshot while the account is flat and both cohorts are stopped."""
    gate.trusted_dir(snapshot, 0o700)
    gate.require(snapshot.resolve() == snapshot, "CAPACITY_RECOVERY_INVENTORY_INVALID")
    manifest_path = snapshot / "manifest.json"
    gate.root_immutable(manifest_path, mode=0o400)
    manifest = manifest_path.read_bytes()
    gate.require(gate.sha256(manifest) == manifest_digest, "CAPACITY_RECOVERY_SNAPSHOT_CHANGED")
    value = json.loads(manifest)
    rows = value["files"]
    gate.require(value.get("schema") == "disdex-aster-capacity-rollback/v1"
                 and [row["path"] for row in rows] == [path.as_posix() for path in paths]
                 and set(expected_current) == set(paths), "CAPACITY_RECOVERY_INVENTORY_INVALID")
    current = fingerprints(paths, deploy_uid)
    originals = {}
    for index, (path, row) in enumerate(zip(paths, rows, strict=True)):
        previous = row["previous"]
        gate.require(current[path] in (previous, expected_current[path]), "CAPACITY_RECOVERY_TARGET_CHANGED")
        raw = None
        if previous is not None:
            backup = snapshot / f"{index:03d}.bin"
            gate.root_immutable(backup, mode=0o400)
            gate.require(0 <= backup.stat().st_size <= MAX_BYTES, "CAPACITY_RECOVERY_SNAPSHOT_CHANGED")
            raw = backup.read_bytes()
            gate.require(gate.sha256(raw) == previous["sha256"], "CAPACITY_RECOVERY_SNAPSHOT_CHANGED")
        originals[path] = previous, raw
    for path, (previous, raw) in originals.items():
        observed, _ = read_known_file(path, deploy_uid)
        gate.require(observed == current[path], "CAPACITY_RECOVERY_TARGET_CHANGED")
        if observed == previous:
            continue
        if raw is None:
            path.unlink()
            sync_directory(path.parent)
        else:
            restore_one(path, raw, previous)
        gate.require(read_known_file(path, deploy_uid)[0] == previous, "CAPACITY_RECOVERY_READBACK_FAILED")

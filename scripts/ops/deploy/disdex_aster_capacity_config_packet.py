"""Store the joint candidate configuration and exact boot rollback data privately."""
import os
from pathlib import Path
import shutil
import stat
import tempfile

import disdex_runner_scoped_order_enable as gate


SYSTEMD = Path("/etc/systemd/system")
PRIVATE_ROOT = Path("/var/lib/disdex/unified-deploy/aster-capacity-config-packets")


def immutable_bytes(path, mode=None, *, release_digest=None):
    if release_digest is None:
        gate.root_immutable(path, mode=mode)
    else:
        gate._bundle_file_metadata(path, allow_bundle_gid_normalization=True)
    gate.require(path.resolve() == path, "CAPACITY_ADMISSION_ARTIFACT_PATH_INVALID")
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
        info = os.fstat(stream.fileno())
        groups = (0,) if release_digest is None else (0, 1000)
        gate.require(stat.S_ISREG(info.st_mode) and info.st_uid == 0 and info.st_gid in groups
                     and (info.st_mode & 0o222) == 0 and 0 < info.st_size <= 1_048_576
                     and (mode is None or stat.S_IMODE(info.st_mode) == mode),
                     "CAPACITY_ADMISSION_ARTIFACT_UNTRUSTED")
        raw = stream.read()
    gate.require(release_digest is None or gate.sha256(raw) == release_digest,
                 "CAPACITY_ADMISSION_RELEASE_ARTIFACT_CHANGED")
    return raw


def validate_absent_targets(paths):
    for path in paths:
        gate.require(not path.exists() and not path.is_symlink(), "CAPACITY_TARGET_ALREADY_CONFIGURED")


def build_config_packet(rendered, pins_before, pins_after, boot_before, timer, timer_bytes, layout_hash, run,
                        *, successor_boot=None):
    gate.require(gate.SHA256_RE.fullmatch(layout_hash) and gate.RUN_ID_RE.fullmatch(run),
                 "CAPACITY_CONFIG_PACKET_IDENTITY_INVALID")
    gate.require(timer not in rendered, "CAPACITY_CONFIG_PACKET_DUPLICATE_TIMER")
    files = {"rollback-pins.json": pins_before, "successor-pins.json": pins_after, "rollback-boot.json": boot_before}
    if successor_boot is not None:
        files["successor-boot.json"] = successor_boot
    proposed = {**rendered, timer: timer_bytes}
    inventory = []
    for index, (path, raw) in enumerate(sorted(proposed.items()), 1):
        gate.require(path.is_relative_to(SYSTEMD) and ".." not in path.parts and path.suffix in {".conf", ".service"},
                     "CAPACITY_CONFIG_TARGET_INVALID")
        filename = f"systemd-{index:03d}.conf"
        files[filename] = raw
        inventory.append({"target": path.as_posix(), "file": filename, "sha256": gate.sha256(raw)})
    manifest = {"schema": "disdex-aster-capacity-config-packet/v1", "scopeEvidenceSha256": layout_hash,
                "runId": run, "newFiles": inventory,
                "filesSha256": {name: gate.sha256(raw) for name, raw in files.items()},
                "activationPerformed": False}
    return files, manifest


def verify_config_packet(identifier, manifest_digest, files, manifest):
    """Read only the exact packet reconstructed from the reviewed configuration."""
    layout_hash, run = manifest["scopeEvidenceSha256"], manifest["runId"]
    gate.require(gate.SHA256_RE.fullmatch(layout_hash) and gate.RUN_ID_RE.fullmatch(run)
                 and identifier == layout_hash + "-" + run, "CAPACITY_CONFIG_PACKET_IDENTITY_INVALID")
    directory = PRIVATE_ROOT / identifier
    gate.trusted_dir(PRIVATE_ROOT, 0o700)
    gate.trusted_dir(directory, 0o700)
    gate.require(directory.resolve() == directory, "CAPACITY_PACKET_DIRECTORY_INVALID")
    content = immutable_bytes(directory / "manifest.json", 0o400)
    gate.require(gate.sha256(content) == manifest_digest and content == gate.canonical(manifest),
                 "CAPACITY_CONFIG_PACKET_MANIFEST_MISMATCH")
    gate.require({path.name for path in directory.iterdir()} == files.keys() | {"manifest.json"},
                 "CAPACITY_CONFIG_PACKET_FILES_MISMATCH")
    verified = {}
    for name, expected in files.items():
        raw = immutable_bytes(directory / name, 0o400)
        gate.require(raw == expected, "CAPACITY_CONFIG_PACKET_CONTENT_MISMATCH:" + name)
        verified[name] = raw
    return verified


def sync_directory(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def publish_config_packet(rendered, pins_before, pins_after, boot_before, timer, timer_bytes, layout_hash, run,
                          *, successor_boot=None):
    files, manifest = build_config_packet(rendered, pins_before, pins_after, boot_before, timer,
                                          timer_bytes, layout_hash, run, successor_boot=successor_boot)
    validate_absent_targets([*rendered, timer])
    gate.trusted_dir(PRIVATE_ROOT.parent)
    PRIVATE_ROOT.mkdir(mode=0o700, exist_ok=True)
    gate.trusted_dir(PRIVATE_ROOT, 0o700)
    destination = PRIVATE_ROOT / (layout_hash + "-" + run)
    validate_absent_targets([destination])
    temporary = Path(tempfile.mkdtemp(prefix=".config-", dir=PRIVATE_ROOT))
    try:
        for name, raw in files.items():
            gate.install_exact(temporary / name, raw, mode=0o400)
        content = gate.canonical(manifest)
        gate.install_exact(temporary / "manifest.json", content, mode=0o400)
        sync_directory(temporary)
        os.rename(temporary, destination)
        sync_directory(PRIVATE_ROOT)
    finally:
        if temporary.exists():
            shutil.rmtree(temporary)
    manifest_digest = gate.sha256(content)
    verify_config_packet(destination.name, manifest_digest, files, manifest)
    return {"configurationPacket": destination.name, "configurationPacketManifestSha256": manifest_digest}

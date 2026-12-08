"""Store the joint candidate configuration and exact boot rollback data privately."""
import os
from pathlib import Path
import shutil
import tempfile

import disdex_runner_scoped_order_enable as gate


SYSTEMD = Path("/etc/systemd/system")
PRIVATE_ROOT = Path("/var/lib/disdex/unified-deploy/aster-capacity-config-packets")


def validate_absent_targets(paths):
    for path in paths:
        gate.require(not path.exists() and not path.is_symlink(), "CAPACITY_TARGET_ALREADY_CONFIGURED")


def build_config_packet(rendered, pins_before, pins_after, boot_before, timer, timer_bytes, layout_hash, run):
    gate.require(gate.SHA256_RE.fullmatch(layout_hash) and gate.RUN_ID_RE.fullmatch(run),
                 "CAPACITY_CONFIG_PACKET_IDENTITY_INVALID")
    gate.require(timer not in rendered, "CAPACITY_CONFIG_PACKET_DUPLICATE_TIMER")
    files = {"rollback-pins.json": pins_before, "successor-pins.json": pins_after, "rollback-boot.json": boot_before}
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


def sync_directory(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def publish_config_packet(rendered, pins_before, pins_after, boot_before, timer, timer_bytes, layout_hash, run):
    files, manifest = build_config_packet(rendered, pins_before, pins_after, boot_before, timer,
                                          timer_bytes, layout_hash, run)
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
    return {"configurationPacket": destination.name, "configurationPacketManifestSha256": gate.sha256(content)}

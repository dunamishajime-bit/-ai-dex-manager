"""Render the original boot verifier's exact authority manifest for all seven candidates."""
import json
import os
from pathlib import Path
import stat

import disdex_runner_scoped_order_enable as gate


SYSTEMD = Path("/etc/systemd/system")
H48_AUTHORITY = Path("/etc/disdex/stable4/h48-stop8")
OPS = Path("/var/lib/disdex/unified-deploy")
HYPE = "HYPE_TREND_LONG"
V4 = "V12_V4"
SOURCE_HASHES = {
    gate.COMMON_MODULE: "3c349bb7ed3363a5b5c69f6693b4a21bcbca37c94b437aec88eb804efa36f0a6",
    "lib/runner-order-permit.ts": "87863a82f2cefa1c9e5f59f9ba1d639051451c2c5ebaf5e8ab3eb79ac7f2516e",
    gate.V96_RISK_MODULE: "00a516fca1b247b57c04507f98f680995d275f24338697cb8c70f21e9686fe47",
}


def candidate_authority_source(source, relative):
    gate.require(gate.SHA_RE.fullmatch(source), "CAPACITY_BOOT_AUTHORITY_IDENTITY_INVALID")
    path = gate.RELEASE_ROOT / source / relative
    gate.require(path.resolve() == path, "CAPACITY_BOOT_AUTHORITY_SOURCE_UNTRUSTED")
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
        meta = os.fstat(stream.fileno())
        gate.require(stat.S_ISREG(meta.st_mode) and meta.st_uid == 0 and meta.st_gid in (0, 1000)
                     and not meta.st_mode & 0o222 and 0 < meta.st_size <= 2_000_000,
                     "CAPACITY_BOOT_AUTHORITY_SOURCE_UNTRUSTED")
        raw = stream.read()
    gate.require(gate.sha256(raw) == SOURCE_HASHES[relative], "CAPACITY_BOOT_AUTHORITY_SOURCE_CHANGED")
    return raw


def render_six_authorities(bundle, bundle_digest, documents, now):
    rows = bundle["runners"]
    gate.require(documents.keys() == {row["runner"] for row in rows}, "BUNDLE_ACTIVATION_MEMBERS_INVALID")
    permits = [json.loads(documents[row["runner"]]) for row in rows]
    approval_ids = {permit["approvalId"] for permit in permits}
    gate.require(len(approval_ids) == 1, "BUNDLE_ACTIVATION_PERMIT_MISMATCH")
    approval_id = next(iter(approval_ids))
    marker = gate._build_bundle_activation(rows, permits, approval_id=approval_id,
                                         hold_digest=bundle["globalHoldSha256"], now_ms=now,
                                         plan_sha256=bundle_digest)
    rendered = {}
    for row in rows:
        scope, source = row["runner"], row["sourceSha"]
        paths = gate._permit_locations(scope, source)
        module_location = paths["permit_module"].as_posix()
        rendered[scope] = {
            paths["permit"]: documents[scope],
            paths["permit_module"]: candidate_authority_source(source, "lib/runner-order-permit.ts"),
            paths["env"]: gate.build_env(runner=scope, source_sha=source, plan_sha256=row["planSha256"],
                                         approval_id=approval_id, permit=paths["permit"]),
            paths["overlay_source"]: gate.build_common_kill_switch_overlay(
                candidate_authority_source(source, gate.COMMON_MODULE), runner=scope,
                permit_module_path=module_location),
        }
        if scope in gate.V96_PERMIT_RUNNERS:
            rendered[scope][paths["v96_overlay"]] = gate.build_v96_kill_switch_overlay(
                candidate_authority_source(source, gate.V96_RISK_MODULE), runner=scope,
                permit_module_path=module_location)
    return gate.canonical(marker), rendered


def expected_authorities(scope, source, bundle_digest):
    gate.require(gate.SHA_RE.fullmatch(source) and gate.SHA256_RE.fullmatch(bundle_digest),
                 "CAPACITY_BOOT_AUTHORITY_IDENTITY_INVALID")
    if scope == HYPE:
        return {
            H48_AUTHORITY / (source + ".order-enable.json"),
            H48_AUTHORITY / (source + ".json"),
            OPS / "h48-stop8-issuance" / (source + ".json"),
            OPS / "owner-approval-public.pem",
        }
    locations = gate._permit_locations(scope, source)
    paths = {locations[key] for key in ("permit", "env", "overlay_source", "permit_module")}
    paths.add(gate.PERMIT_ROOT / "bundles" / (bundle_digest + ".active.json"))
    if scope in gate.V96_PERMIT_RUNNERS:
        paths.add(locations["v96_overlay"])
    if scope == V4:
        paths.add(Path("/etc/disdex/v12-v4-time-stop-approvals") / (source + ".json"))
    return paths


def build_successor_boot_plan(previous, targets, unit_files, authorities, bundle_digest):
    """Use reviewed digests only. The Root verifier later checks the effective paths and bytes."""
    active_rows = previous["runners"]
    scopes = set(gate.RUNNER_SPECS) | {HYPE}
    gate.require(previous.get("schema") == "disdex-pinned-boot-restore/v1"
                 and len(active_rows) == len(scopes)
                 and {row["scope"] for row in active_rows} == scopes == targets.keys() == authorities.keys(),
                 "CAPACITY_BOOT_SCOPE_MISMATCH")
    rows = []
    used = set()
    for old in active_rows:
        scope = old["scope"]
        source, unit = targets[scope]
        gate.require(gate.SHA_RE.fullmatch(source) and source != old["sha"]
                     and old["unit"].endswith("@" + old["sha"] + ".service")
                     and unit == old["unit"].replace(old["sha"], source),
                     "CAPACITY_BOOT_PIN_INVALID:" + scope)
        template = unit.split("@", 1)[0] + "@.service"
        fragments = {SYSTEMD / name for name in (unit, template)}
        # Use only each unit's fragment and drop-ins. The broker and history
        # timer are independently verified dependencies, not runner drop-ins.
        dropins = {path.parent / (path.name + ".d") for path in fragments}
        files = {path: checksum for path, checksum in unit_files.items()
                 if path in fragments or (path.parent in dropins and path.suffix == ".conf")}
        gate.require(len(files.keys() & fragments) == 1, "CAPACITY_BOOT_FRAGMENT_MISMATCH:" + scope)
        used.update(files)
        gate.require(authorities[scope].keys() == expected_authorities(scope, source, bundle_digest),
                     "CAPACITY_BOOT_AUTHORITY_SCOPE_MISMATCH:" + scope)
        artifacts = {**files, **authorities[scope]}
        gate.require(all(isinstance(digest, str) and gate.SHA256_RE.fullmatch(digest)
                         for digest in artifacts.values()), "CAPACITY_BOOT_DIGEST_INVALID:" + scope)
        rows.append({"scope": scope, "sha": source, "unit": unit, "pin": [source, unit],
                     "artifacts": [[path.as_posix(), digest] for path, digest in sorted(artifacts.items())]})
    v4_broker = SYSTEMD / ("disdex-v4-rate-budget-broker@" + targets[V4][0] + ".service")
    gate.require(unit_files.keys() - used <= {v4_broker}, "CAPACITY_BOOT_UNIT_FILE_UNBOUND")
    return {**previous, "runners": rows}

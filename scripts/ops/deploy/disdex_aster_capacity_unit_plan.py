"""Render exact replacement service files without changing installed units."""
import json
import os
from pathlib import Path
import re
import shlex
import stat

import disdex_runner_scoped_order_enable as gate
from disdex_h48_stop8_native_unit import h48_native_dropin
from disdex_aster_capacity_recovery_files import read_known_file


SYSTEMD = Path("/etc/systemd/system")
CACHE = gate.ASTER_CONFIRMED_CACHE
FINAL = "zzzzzzzzzz-runner-scoped-order-enable.conf"
HYPE_NATIVE = "~~~~disdex-h48-native-preactivation.conf"
HYPE_CACHE = "~~~~zz-aster-capacity-live.conf"
V4_CACHE = "zzzzzzzzzzz-aster-capacity-v4.conf"
V4_OVERLAY = ("disdex-aster-global-rate-budget.ts", "disdex-aster-rate-budget-policy.ts")
V4_BROKER = "b78b0a6eee05bfdfd93e7a5414f2dc17ff8d4d7d6f61b1f3a66f9487ddfde1a3"
MONITOR_ROOT = Path('/var/lib/disdex/stable4-dd30-monitor')
FET_OWNER_ENV = "DISDEX_Q102_RUNTIME_SHA"


def bind_q102_owner(dropin: bytes, fet_sha: str, q102_sha: str) -> bytes:
    """Bind the FET ownership reader to Q102 over any legacy EnvironmentFile."""
    if not all(re.fullmatch(r"[0-9a-f]{40}", value) for value in (fet_sha, q102_sha)):
        raise ValueError("FET_Q102_PIN_SHA_INVALID")
    lines = dropin.decode("utf-8").splitlines(keepends=True)
    entrypoint = (f"{(gate.RELEASE_ROOT / fet_sha).as_posix()}/node_modules/.bin/tsx "
                  "scripts/disdex-fet-brk48-live-runner.ts --daemon")
    prefix = "ExecStart=/bin/sh -ec 'export "
    suffix = f"; exec {entrypoint}'\n"
    starts = [i for i, line in enumerate(lines) if line.startswith(prefix)]
    if lines.count("ExecStart=\n") != 1 or len(starts) != 1 or not lines[starts[0]].endswith(suffix):
        raise ValueError("FET_Q102_PIN_EXECSTART_UNVERIFIED")
    index = starts[0]
    env_prefix = f"Environment={FET_OWNER_ENV}="
    bindings = [line for line in lines if FET_OWNER_ENV in line and not line.startswith("ExecStart=")]
    exports = lines[index][len(prefix):-len(suffix)].split(" ")
    current = [value for value in exports if FET_OWNER_ENV in value]
    if bindings != [f"Environment={value}\n" for value in current] or len(current) > 1 or any(
            not re.fullmatch(rf"{FET_OWNER_ENV}=[0-9a-f]{{40}}", value) for value in current):
        raise ValueError("FET_Q102_PIN_EXISTING_BINDING_INVALID")
    assignment = f"{FET_OWNER_ENV}={q102_sha}"
    exports = [value for value in exports if value not in current] + [assignment]
    lines[index] = prefix + " ".join(exports) + suffix
    if bindings:
        lines[lines.index(bindings[0])] = f"{env_prefix}{q102_sha}\n"
    else:
        lines.insert(lines.index("ExecStart=\n"), f"{env_prefix}{q102_sha}\n")
    return "".join(lines).encode("utf-8")


def runtime_namespace_directories(inputs):
    source = inputs['releases']['peers']['sha']
    approved = {gate.CAPACITY_V52_SOURCE_SHA: ("fet", "pengu", "idle"),
                gate.P91_GUARD_RUNTIME: ("pengu",), gate.GUARD_PEER_SOURCE_SHA: ("fet", "idle"),
                gate.IDLE_VOLUME_SOURCE_SHA: ("idle",)}
    gate.require(source in approved, "CAPACITY_NAMESPACE_SOURCE_NOT_APPROVED")
    requested = inputs.get("namespaceScopes", approved[source])
    gate.require(isinstance(requested, (tuple, list)) and requested and set(requested) <= set(approved[source]),
                 "CAPACITY_NAMESPACE_SCOPE_NOT_APPROVED")
    return {MONITOR_ROOT / source / name for name in requested}


def prepare_runtime_namespace_directories(inputs, *, create=False):
    """Provision only empty, isolated sandbox paths; never copy or reset state."""
    gate.trusted_dir(MONITOR_ROOT)
    directories = runtime_namespace_directories(inputs)
    parent = next(iter(directories)).parent
    for path, uid, gid, mode in [(parent, 0, 0, 0o755),
                                 *((p, 1000, 1000, 0o700) for p in sorted(directories))]:
        if not path.exists() and not path.is_symlink():
            if not create:
                continue
            gate.require(os.geteuid() == 0, 'CAPACITY_NAMESPACE_ROOT_REQUIRED')
            path.mkdir(mode=mode)
            fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            try:
                os.fchown(fd, uid, gid)
                os.fchmod(fd, mode)
                os.fsync(fd)
            finally:
                os.close(fd)
        meta = path.lstat()
        gate.require(path.resolve() == path and not path.is_symlink() and stat.S_ISDIR(meta.st_mode)
                     and meta.st_uid == uid and meta.st_gid == gid and stat.S_IMODE(meta.st_mode) == mode,
                     'CAPACITY_NAMESPACE_DIRECTORY_UNTRUSTED')


def namespace_sources(targets, rendered, preserved):
    required = set()
    for source, unit in targets.values():
        template = unit.split('@', 1)[0] + '@.service'
        names = {unit, template}
        def belongs(path):
            return path.name in names or path.parent.name in {n + '.d' for n in names}
        files = {path: raw for path, raw in rendered.items() if belongs(path)}
        files.update({path: path.read_bytes() for path in preserved if belongs(path)})
        for raw in files.values():
            for line in raw.decode('utf8').splitlines():
                key, _, value = line.partition('=')
                if key not in {'ReadWritePaths', 'ReadOnlyPaths', 'BindReadOnlyPaths', 'BindPaths'}:
                    continue
                for token in shlex.split(value.replace('%i', source)):
                    if token.startswith('-'):
                        continue  # Explicit existing systemd optional-path semantics.
                    path = token.lstrip('+').split(':', 1)[0]
                    gate.require(path.startswith('/') and '%' not in path, 'CAPACITY_NAMESPACE_PATH_INVALID')
                    required.add(Path(path))
    return required


def verify_namespace_sources(targets, rendered, preserved, *, planned_files=(), planned_dirs=()):
    planned = set(planned_files) | set(planned_dirs)
    for path in tuple(planned):
        planned.update(path.parents)
    for path in namespace_sources(targets, rendered, preserved):
        gate.require(path.exists() or path in planned, 'CAPACITY_NAMESPACE_SOURCE_MISSING')


def rebase_unit_file(path, raw, before, after):
    gate.require(path.is_relative_to(SYSTEMD), "CAPACITY_UNIT_ARTIFACT_OUTSIDE_SYSTEMD")
    current, target = (name.split("@", 1)[1].split(".", 1)[0] for name in (before, after))
    gate.require(gate.SHA_RE.fullmatch(current) and gate.SHA_RE.fullmatch(target)
                 and before.split("@", 1)[0] == after.split("@", 1)[0], "CAPACITY_UNIT_IDENTITY_INVALID")
    if path == SYSTEMD / before:
        destination = SYSTEMD / after
    elif path.parent == SYSTEMD / (before + ".d"):
        destination = SYSTEMD / (after + ".d") / path.name
    else:
        gate.require(path == SYSTEMD / (before.split("@", 1)[0] + "@.service")
                     or path.parent == SYSTEMD / (before.split("@", 1)[0] + "@.service.d"),
                     "CAPACITY_UNKNOWN_SHARED_UNIT_ARTIFACT")
        return path, raw
    return destination, raw.replace(current.encode("ascii"), target.encode("ascii"))


def render_hype_cache(source, plan, *, canonical_margin_guard=False):
    baseline = h48_native_dropin(source, plan)
    assignments = f"DISDEX_ASTER_SHARED_CLOSED_BARS=true DISDEX_ASTER_SHARED_CLOSED_BARS_DIR={CACHE}"
    tag = b"ExecStart=/usr/bin/env "
    gate.require(baseline.count(tag) == 1, "CAPACITY_HYPE_COMMAND_INVALID")
    writable = [CACHE]
    if canonical_margin_guard:
        assignments += " " + " ".join(gate.CANONICAL_MARGIN_GUARD_ENV)
        writable.append(gate.CANONICAL_MARGIN_GUARD_DIR)
    return baseline.replace(tag, tag + assignments.encode("ascii") + b" ") + f"ReadWritePaths={' '.join(writable)}\n".encode("ascii")


def render_v4_cache(source):
    gate.require(gate.SHA_RE.fullmatch(source), "CAPACITY_UNIT_IDENTITY_INVALID")
    release = (gate.RELEASE_ROOT / source).as_posix()
    broker = f"disdex-v4-rate-budget-broker@{source}.service"
    mounts = "".join(f"BindReadOnlyPaths={release}/deploy/v4-staged-overlay/files/lib/{name}.src:{release}/lib/{name}\n"
                     for name in V4_OVERLAY)
    public_evidence = (f"BindReadOnlyPaths={gate.H48_RUNTIME_EVIDENCE_ROOT.as_posix()}:"
                       f"{gate.H48_PRIVATE_EVIDENCE_ROOT.as_posix()}\n")
    return (f"[Unit]\nRequires={broker}\nAfter={broker}\n\n[Service]\n" + mounts + public_evidence).encode("ascii")


def read_broker_template(path):
    metadata = path.lstat()
    gate.require(path.resolve() == path and stat.S_ISREG(metadata.st_mode) and metadata.st_uid == 0
                 and metadata.st_gid in (0, 1000) and stat.S_IMODE(metadata.st_mode) == 0o444,
                 "CAPACITY_V4_BROKER_TEMPLATE_UNTRUSTED")
    raw = path.read_bytes()
    gate.require(gate.sha256(raw) == V4_BROKER, "CAPACITY_V4_BROKER_TEMPLATE_CHANGED")
    return raw


def verify_preserved_unit_artifacts(preserved):
    """Keep root-managed systemd configuration byte-exact, including 0644 files."""
    for path, digest in preserved.items():
        gate.require(path.is_relative_to(SYSTEMD), "CAPACITY_PRESERVED_CONFIG_OUTSIDE_SYSTEMD")
        metadata, raw = read_known_file(path, 1000)
        gate.require(metadata is not None and raw is not None
                     and metadata['uid'] == metadata['gid'] == 0 and not metadata['mode'] & 0o022
                     and len(raw) <= 1_048_576 and gate.sha256(raw) == digest,
                     "CAPACITY_PRESERVED_CONFIG_CHANGED")


def build_next_pins(previous_raw, current, targets, *, scoped=False):
    pins = json.loads(previous_raw)
    rows = {row["scope"]: row for row in current["runners"]}
    gate.require(len(rows) == 7 and targets
                 and (targets.keys() <= rows.keys() if scoped else rows.keys() == targets.keys()),
                 "CAPACITY_TARGET_PIN_SCOPE_INVALID")
    for scope, (source, service) in targets.items():
        prior = pins["runners"][scope]
        expected = rows[scope]
        gate.require([prior.get("sha"), prior.get("serviceUnit")] == expected["pin"],
                     "CAPACITY_ROLLBACK_PIN_CHANGED:" + scope)
        gate.require(gate.SHA_RE.fullmatch(source) and service == expected["unit"].replace(expected["sha"], source),
                     "CAPACITY_TARGET_PIN_INVALID:" + scope)
        prior.update(sha=source, serviceUnit=service, releaseRoot=(gate.RELEASE_ROOT / source).as_posix(),
                     monitorOnly=False)
        if scope == "HYPE_TREND_LONG":
            prior["h48TimeOnly"] = False
    return gate.canonical(pins)


def render_unit_layout(inputs, current, bundle, hype_plan, *, canonical_margin_guard=False, scopes=None):
    old_rows = {row["scope"]: row for row in current["runners"]}
    selected = old_rows.keys() if scopes is None else frozenset(scopes)
    gate.require(selected and selected <= old_rows.keys(), "CAPACITY_SCOPED_UNIT_SET_INVALID")
    targets = {row["runner"]: (row["sourceSha"], row["unitTemplate"].format(sha=row["sourceSha"]))
               for row in bundle["runners"] if row["runner"] in selected}
    if "HYPE_TREND_LONG" in selected:
        source = inputs["releases"]["hype"]["sha"]
        targets["HYPE_TREND_LONG"] = (source, f"disdex-hype-long@{source}.service")
    gate.require(targets.keys() == selected, "CAPACITY_SCOPED_UNIT_TARGETS_INCOMPLETE")
    rendered = {}
    preserved = {}
    for scope, (source, target) in targets.items():
        old = old_rows[scope]
        for name, checksum in old["artifacts"]:
            path = Path(name)
            if not path.is_relative_to(SYSTEMD) or path.name in (FINAL, HYPE_NATIVE):
                continue
            metadata = path.lstat()
            gate.require(stat.S_ISREG(metadata.st_mode) and metadata.st_uid == metadata.st_gid == 0
                         and not metadata.st_mode & 0o022, "CAPACITY_UNIT_ARTIFACT_UNTRUSTED")
            raw = path.read_bytes()
            gate.require(path.resolve() == path and gate.sha256(raw) == checksum, "CAPACITY_UNIT_ARTIFACT_CHANGED")
            destination, data = rebase_unit_file(path, raw, old["unit"], target)
            if destination == path:
                preserved[path] = checksum
            else:
                rendered[destination] = data
        dropin = SYSTEMD / (target + ".d")
        if scope == "HYPE_TREND_LONG":
            installed = dropin / HYPE_NATIVE
            gate.root_immutable(installed, mode=0o444)
            gate.require(installed.read_bytes() == h48_native_dropin(source, hype_plan),
                         "CAPACITY_HYPE_NATIVE_DROPIN_CHANGED")
            preserved[installed] = gate.sha256(installed.read_bytes())
            rendered[dropin / HYPE_CACHE] = render_hype_cache(
                source, hype_plan, canonical_margin_guard=canonical_margin_guard)
        else:
            paths = gate._permit_locations(scope, source)
            rendered[dropin / FINAL] = gate.build_dropin(unit=target, runner=scope, source_sha=source,
                overlay_source=paths["overlay_source"], base_target=paths["common"], env_file=paths["env"],
                confirmed_bars_cache=True, staging=True, canonical_margin_guard=canonical_margin_guard)
        if scope == "V12_V4":
            release = gate.RELEASE_ROOT / source
            broker_src = release / "ops/systemd/disdex-v4-rate-budget-broker@.service"
            rendered[SYSTEMD / f"disdex-v4-rate-budget-broker@{source}.service"] = read_broker_template(broker_src)
            rendered[dropin / V4_CACHE] = render_v4_cache(source)
    verify_preserved_unit_artifacts(preserved)
    return targets, rendered, preserved

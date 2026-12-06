#!/usr/bin/env python3
"""Offline metadata audit of the 2026-12-06 VPS baseline observation.

The caller must independently pin the discovery file's SHA256 before running.
No networking, venue requests, state writes, or financial amounts in output.
This checks the captured lineage metadata, not historical financial inheritance.
"""
import argparse
import base64
import copy
import hashlib
import json
import math
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

DISCOVERY_SCHEMA = "gpt01-vps-lineage-discovery/v1"
RESULT_SCHEMA = "gpt01-vps-baseline-lineage-audit/v1"
STUDY_END = 1795851274918
ACCOUNTING_SHA = "2609d22c25e20ea048eb6eca5be477c88597ff9c"
RUNTIMES = ("2543f5c53c8da47c01d08be0999fa7513cf75525", "11aae8ed3f5bad555dd71cb997c27a28b51b8fc3")
RUNNERS = ("V4", "Q102", "PENGU", "FET", "IDLE", "HYPE", "V52")
BASELINE = "/etc/disdex/stable4-live-dd-baseline.json"
LEDGER = "/var/lib/disdex/shared/stable4-live/dd-ledger.json"
BIND_ROOT = "/etc/disdex/stable4-live-dd-bindings"
BIND_PATHS = {f"{BIND_ROOT}/{r}/{s}.json": (r, s) for r in RUNNERS for s in RUNTIMES}
EXPECTED_PATHS = {BASELINE, LEDGER, *BIND_PATHS}
FLAGS = {"historicalInceptionCertified": False, "historicalRunnerPnlCertified": False,
         "financialInheritanceCertified": False, "formalDdAdmissible": False,
         "ddCalculated": False, "orderAuthority": False}
LIMITS = ["Single snapshot cannot prove before/after carry or absence of a prior reset.",
          "Baseline signed observation originals are not included in these 16 files.",
          "Reported uid/gid/mode are observations, not verification of every ancestor's trust.",
          "Hashes bind supplied bytes; provenance still depends on the independently pinned capture.",
          "Only the exact 16 named originals are audited; this is not an exhaustive VPS discovery proof.",
          "Private book, intents and historical account marks are outside this input; no financial replay."]


class AuditError(Exception):
    pass


def require(ok, code):
    if not ok:
        raise AuditError(code)


def integer(value, code, minimum=0, maximum=2**53 - 1):
    require(type(value) is int and minimum <= value <= maximum, code)
    return value


def number(value):
    try:
        ok = type(value) in (int, float) and math.isfinite(value)
    except (OverflowError, TypeError):
        ok = False
    require(ok, "NONFINITE_OR_NONNUMERIC_VALUE")
    return value


def pairs(items):
    result = {}
    for key, value in items:
        require(key not in result, "DUPLICATE_JSON_KEY")
        result[key] = value
    return result


def invalid_constant(_):
    raise AuditError("NONFINITE_JSON_NUMBER")


def float_value(value):
    parsed = float(value)
    require(math.isfinite(parsed), "NONFINITE_JSON_NUMBER")
    return parsed


def strict_json(raw):
    try:
        return json.loads(raw.decode("utf-8"), object_pairs_hook=pairs,
                          parse_constant=invalid_constant, parse_float=float_value)
    except (UnicodeError, ValueError, RecursionError) as exc:
        raise AuditError("INVALID_JSON") from exc


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def encoded(value):
    return (json.dumps(value, sort_keys=True, separators=(",", ":")) + "\n").encode()


def iso(ms):
    return datetime.fromtimestamp(ms / 1000, timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def raw_objects(discovery):
    records = discovery.get("exact")
    require(type(records) is list and len(records) == 16, "EXACT_FILE_COUNT")
    objects, total = {}, 0
    for record in records:
        require(type(record) is dict, "EXACT_RECORD_INVALID")
        path = record.get("path")
        require(type(path) is str and path in EXPECTED_PATHS, "UNSAFE_OR_UNEXPECTED_PATH")
        require(path not in objects, "DUPLICATE_EXACT_PATH")
        for key in ("uid", "gid", "bytes"):
            integer(record.get(key), "EXACT_METADATA_INVALID")
        integer(record.get("mtimeNs"), "EXACT_METADATA_INVALID", 1, 2**127)
        mode = record.get("mode")
        require(type(mode) is str and re.fullmatch(r"0o[0-7]{3,4}", mode), "EXACT_MODE_INVALID")
        mode = int(mode, 8)
        require(mode <= 0o777, "EXACT_MODE_INVALID")
        if path == LEDGER:
            require(record["uid"] in (0, 1000) and not mode & 0o007, "REPORTED_LEDGER_MODE_INVALID")
        else:
            require(record["uid"] == 0 and not mode & 0o222, "REPORTED_ROOT_MODE_INVALID")
            if path in BIND_PATHS:
                require(record["gid"] == 0, "REPORTED_ROOT_MODE_INVALID")
        payload = record.get("rawBase64")
        require(type(payload) is str, "RAW_BASE64_INVALID")
        try:
            raw = base64.b64decode(payload, validate=True)
        except (ValueError, base64.binascii.Error) as exc:
            raise AuditError("RAW_BASE64_INVALID") from exc
        require(base64.b64encode(raw).decode() == payload, "RAW_BASE64_INVALID")
        require(type(record.get("sha256")) is str and re.fullmatch(r"[a-f0-9]{64}", record["sha256"]), "RAW_SHA_INVALID")
        require(len(raw) == record["bytes"], "RAW_BYTE_COUNT_MISMATCH")
        require(sha(raw) == record["sha256"], "RAW_SHA_MISMATCH")
        obj = strict_json(raw)
        require(type(obj) is dict, "RAW_OBJECT_REQUIRED")
        keys = record.get("keys")
        require(type(keys) is list and all(type(k) is str for k in keys)
                and len(keys) == len(set(keys)) and set(keys) == set(obj), "RECORDED_KEYS_MISMATCH")
        require(record.get("schema") == obj.get("schema"), "RECORDED_SCHEMA_MISMATCH")
        objects[path] = obj
        total += len(raw)
    require(set(objects) == EXPECTED_PATHS, "EXACT_PATH_SET_MISMATCH")
    return objects, total


def audit(raw, expected_sha):
    require(type(expected_sha) is str and re.fullmatch(r"[a-f0-9]{64}", expected_sha), "EXTERNAL_DISCOVERY_PIN_REQUIRED")
    require(sha(raw) == expected_sha, "DISCOVERY_SHA_MISMATCH")
    d = strict_json(raw)
    require(type(d) is dict and d.get("schema") == DISCOVERY_SCHEMA, "DISCOVERY_SCHEMA_INVALID")
    captured = integer(d.get("capturedAtMs"), "CAPTURE_TIME_INVALID", 1, 253402300799999)
    integer(d.get("euid"), "COLLECTOR_EUID_INVALID")
    require(d.get("errors") == [] and type(d.get("errors")) is list, "CAPTURE_ERRORS_PRESENT")
    require(d.get("limits") == [] and type(d.get("limits")) is list, "CAPTURE_LIMITS_PRESENT")
    require(type(d.get("scope")) is dict and type(d.get("files")) is list, "CAPTURE_SCOPE_INVALID")
    current = d.get("currentRelease")
    require(type(current) is dict and all(type(k) is str and type(v) is str for k, v in current.items()), "CURRENT_RELEASE_METADATA_INVALID")
    objects, byte_count = raw_objects(d)
    b, ledger = objects[BASELINE], objects[LEDGER]
    require(b.get("schema") == "stable4-live-baseline/v1", "BASELINE_SCHEMA_INVALID")
    baseline = integer(b.get("atMs"), "BASELINE_TIME_INVALID", 1, captured)
    require(baseline > STUDY_END, "BASELINE_NOT_AFTER_STUDY_END")
    require(b.get("basis") == "FIRST_NATIVE_ACCOUNTING_ACTIVATION_FLAT", "BASELINE_BASIS_INVALID")
    require(b.get("historicalRunnerPnlCertified") is False, "HISTORICAL_FLAG_NOT_FALSE")
    require(b.get("releaseSha") == ACCOUNTING_SHA, "BASELINE_SOURCE_MISMATCH")
    require(number(b.get("equityUsd")) > 0, "BASELINE_EQUITY_INVALID")
    goal = b.get("ownerGoalId")
    require(type(goal) is str and re.fullmatch(r"[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}", goal), "BASELINE_GOAL_INVALID")
    require(type(b.get("venueEvidenceSha256")) is str and re.fullmatch(r"[a-f0-9]{64}", b["venueEvidenceSha256"]), "BASELINE_EVIDENCE_HASH_INVALID")
    require(ledger.get("schema") == "stable4-cumulative-dd-ledger/v1", "LEDGER_SCHEMA_INVALID")
    state, live = ledger.get("state"), ledger.get("liveEvidence")
    require(type(state) is dict and state.get("schema") == "disdex-runner-cumulative-dd/v1", "STATE_SCHEMA_INVALID")
    require(state.get("releaseSha") == ACCOUNTING_SHA, "LEDGER_SOURCE_MISMATCH")
    updated = integer(state.get("updatedAt"), "LEDGER_TIME_INVALID", baseline + 1, captured)
    require(captured - updated <= 120000, "LEDGER_STALE_AT_CAPTURE")
    require(type(state.get("proofId")) is str and re.fullmatch(r"live:[a-f0-9]{64}", state["proofId"]), "LEDGER_PROOF_INVALID")
    require(number(state.get("accountEquityUsd")) > 0, "LEDGER_EQUITY_INVALID")
    for key in ("netMtmPnlUsd", "runners"):
        require(type(state.get(key)) is dict and set(state[key]) == set(RUNNERS), "RUNNER_SET_INVALID")
    for runner in RUNNERS:
        number(state["netMtmPnlUsd"][runner])
        row = state["runners"][runner]
        require(type(row) is dict and set(row) == {"index", "peak", "currentDd", "maximumDd"}, "RUNNER_ROW_INVALID")
        index, peak, dd, maximum = (number(row[k]) for k in ("index", "peak", "currentDd", "maximumDd"))
        require(0 < index <= peak and 0 <= dd <= maximum <= 1
                and abs(dd - max(0, 1 - index / peak)) <= 1e-9, "RUNNER_DD_INCONSISTENT")
    require(type(live) is dict and live.get("source") == "SIGNED_LIVE_ACCOUNT_MTM_SINCE_BASELINE"
            and live.get("status") == "RECONCILED", "LIVE_EVIDENCE_INVALID")
    require(integer(live.get("baselineAt"), "LIVE_BASELINE_INVALID", 1) == baseline, "LIVE_BASELINE_MISMATCH")
    counts = {k: integer(live.get(k), "LIVE_COUNTS_INVALID") for k in ("openPositions", "ownedFills", "incomeRows")}
    writer_pid = integer(live.get("writerPid"), "WRITER_PID_INVALID", 1)
    binding_keys = {"schema", "runner", "runtimeSha", "accountingSourceSha", "baselineAt", "ownerGoalId", "issuedAt", "orderAuthority", "resetsAccounting"}
    for path, (runner, runtime) in BIND_PATHS.items():
        bind = objects[path]
        require(set(bind) == binding_keys and bind.get("schema") == "stable4-live-dd-source-binding/v1", "BINDING_SCHEMA_INVALID")
        require(bind["runner"] == runner and bind["runtimeSha"] == runtime, "BINDING_CONTEXT_MISMATCH")
        require(bind["accountingSourceSha"] == ACCOUNTING_SHA, "BINDING_SOURCE_MISMATCH")
        require(integer(bind["baselineAt"], "BINDING_TIME_INVALID", 1) == baseline, "BINDING_BASELINE_MISMATCH")
        integer(bind["issuedAt"], "BINDING_TIME_INVALID", baseline, captured)
        require(bind["ownerGoalId"] == goal, "BINDING_GOAL_MISMATCH")
        require(bind["orderAuthority"] is False and bind["resetsAccounting"] is False, "BINDING_FLAGS_NOT_FALSE")
    service = d.get("writerService")
    require(type(service) is dict and type(service.get("exit")) is int and service["exit"] == 0, "WRITER_OBSERVATION_FAILED")
    p = service.get("properties")
    require(type(p) is dict, "WRITER_PROPERTIES_INVALID")
    for key in ("MainPID", "NRestarts"):
        require(type(p.get(key)) is str and re.fullmatch(r"[0-9]{1,16}", p[key]), "WRITER_COUNTER_INVALID")
        integer(int(p[key]), "WRITER_COUNTER_INVALID", 1 if key == "MainPID" else 0)
    require(int(p["MainPID"]) == writer_pid and p.get("ActiveState") == "active"
            and p.get("SubState") == "running", "WRITER_STATE_MISMATCH")
    require(p.get("WorkingDirectory") == "/home/deploy/disdex-trading/releases/" + ACCOUNTING_SHA, "WRITER_SOURCE_MISMATCH")
    return {"schema": RESULT_SCHEMA, "status": "PASS", "conclusion": "OBSERVED_POST_BASELINE_LINEAGE_METADATA_CONSISTENT",
            "discoverySha256": expected_sha, "verifiedRawFiles": 16, "verifiedRawBytes": byte_count,
            "capturedAtMs": captured, "capturedAtUtc": iso(captured), "baselineAtMs": baseline,
            "baselineAtUtc": iso(baseline), "historicalStudyEndMs": STUDY_END,
            "historicalStudyEndUtc": iso(STUDY_END), "baselineAfterHistoricalStudyEnd": True,
            "ledgerUpdatedAtMs": updated, "ledgerAgeAtCaptureMs": captured - updated,
            "accountingSourceSha": ACCOUNTING_SHA, "bindingRuntimeShas": list(RUNTIMES),
            "verifiedRunnerCount": 7, "verifiedBindings": 14, "liveEvidenceCounts": counts,
            "writerPid": writer_pid, "reportedWriterRestarts": int(p["NRestarts"]),
            "checks": ["EXTERNAL_DISCOVERY_PIN", "RAW_SHA256_AND_BYTES", "STRICT_JSON", "EXACT_FILE_SET",
                       "BASELINE_LEDGER_BINDING_IDENTITIES", "FINITE_DD_ROWS", "OBSERVED_WRITER_IDENTITY"],
            "limitations": LIMITS, **FLAGS}


def record(path, value, stamp):
    raw = encoded(value)
    uid = 1000 if path == LEDGER else 0
    return {"path": path, "sha256": sha(raw), "bytes": len(raw), "uid": uid,
            "gid": 0 if path in BIND_PATHS else 1000, "mode": "0o660" if uid else "0o440",
            "mtimeNs": stamp * 1000000, "rawBase64": base64.b64encode(raw).decode(),
            "keys": sorted(value), "schema": value["schema"]}


def fixture():
    at, captured, goal = 1796550648606, 1796550708606, "11111111-2222-3333-4444-555555555555"
    baseline = {"schema": "stable4-live-baseline/v1", "atMs": at, "releaseSha": ACCOUNTING_SHA,
                "equityUsd": 1000, "ownerGoalId": goal, "basis": "FIRST_NATIVE_ACCOUNTING_ACTIVATION_FLAT",
                "historicalRunnerPnlCertified": False, "venueEvidenceSha256": "a" * 64}
    state = {"schema": "disdex-runner-cumulative-dd/v1", "releaseSha": ACCOUNTING_SHA,
             "updatedAt": captured - 1000, "proofId": "live:" + "b" * 64, "accountEquityUsd": 1000,
             "netMtmPnlUsd": dict.fromkeys(RUNNERS, 0),
             "runners": {r: {"index": 1, "peak": 1, "currentDd": 0, "maximumDd": 0} for r in RUNNERS}}
    ledger = {"schema": "stable4-cumulative-dd-ledger/v1", "state": state, "liveEvidence": {
        "source": "SIGNED_LIVE_ACCOUNT_MTM_SINCE_BASELINE", "status": "RECONCILED", "baselineAt": at,
        "writerPid": 12345, "openPositions": 0, "ownedFills": 0, "incomeRows": 0}}
    exact = [record(BASELINE, baseline, at), record(LEDGER, ledger, captured - 1000)]
    for path, (runner, runtime) in BIND_PATHS.items():
        exact.append(record(path, {"schema": "stable4-live-dd-source-binding/v1", "runner": runner,
            "runtimeSha": runtime, "accountingSourceSha": ACCOUNTING_SHA, "baselineAt": at,
            "ownerGoalId": goal, "issuedAt": at + 1000, "orderAuthority": False, "resetsAccounting": False}, at + 1000))
    return {"schema": DISCOVERY_SCHEMA, "capturedAtMs": captured, "euid": 0, "scope": {}, "files": [],
            "exact": exact, "errors": [], "limits": [], "currentRelease": {}, "writerService": {"exit": 0,
            "properties": {"MainPID": "12345", "NRestarts": "0", "ActiveState": "active", "SubState": "running",
                           "WorkingDirectory": "/home/deploy/disdex-trading/releases/" + ACCOUNTING_SHA}}}


def mutate_object(d, path, change):
    index = next(i for i, x in enumerate(d["exact"]) if x["path"] == path)
    old = d["exact"][index]
    obj = strict_json(base64.b64decode(old["rawBase64"]))
    change(obj)
    d["exact"][index] = record(path, obj, old["mtimeNs"] // 1000000)


def self_test():
    base = fixture()
    raw = encoded(base)
    result = audit(raw, sha(raw))
    require(result["verifiedBindings"] == 14 and all(result[k] is False for k in FLAGS), "SELF_TEST_VALID_FAILED")
    first_binding = next(iter(BIND_PATHS))
    tests = [
        ("outer schema", lambda d: d.update(schema="wrong"), "DISCOVERY_SCHEMA_INVALID"),
        ("boolean capture", lambda d: d.update(capturedAtMs=True), "CAPTURE_TIME_INVALID"),
        ("unsafe path", lambda d: d["exact"][0].update(path="/etc/../baseline.json"), "UNSAFE_OR_UNEXPECTED_PATH"),
        ("duplicate path", lambda d: d["exact"].__setitem__(-1, copy.deepcopy(d["exact"][-2])), "DUPLICATE_EXACT_PATH"),
        ("missing file", lambda d: d["exact"].pop(), "EXACT_FILE_COUNT"),
        ("raw hash", lambda d: d["exact"][0].update(sha256="0" * 64), "RAW_SHA_MISMATCH"),
        ("raw bytes", lambda d: d["exact"][0].update(bytes=1), "RAW_BYTE_COUNT_MISMATCH"),
        ("writable baseline", lambda d: d["exact"][0].update(mode="0o640"), "REPORTED_ROOT_MODE_INVALID"),
        ("baseline schema", lambda d: mutate_object(d, BASELINE, lambda x: x.update(schema="wrong")), "BASELINE_SCHEMA_INVALID"),
        ("historical flag", lambda d: mutate_object(d, BASELINE, lambda x: x.update(historicalRunnerPnlCertified=True)), "HISTORICAL_FLAG_NOT_FALSE"),
        ("boolean baseline", lambda d: mutate_object(d, BASELINE, lambda x: x.update(atMs=True)), "BASELINE_TIME_INVALID"),
        ("ledger source", lambda d: mutate_object(d, LEDGER, lambda x: x["state"].update(releaseSha="c" * 40)), "LEDGER_SOURCE_MISMATCH"),
        ("runner missing", lambda d: mutate_object(d, LEDGER, lambda x: x["state"]["runners"].pop("FET")), "RUNNER_SET_INVALID"),
        ("boolean number", lambda d: mutate_object(d, LEDGER, lambda x: x["state"]["netMtmPnlUsd"].update(FET=True)), "NONFINITE_OR_NONNUMERIC_VALUE"),
        ("NaN", lambda d: mutate_object(d, BASELINE, lambda x: x.update(equityUsd=float("nan"))), "NONFINITE_JSON_NUMBER"),
        ("Infinity", lambda d: mutate_object(d, BASELINE, lambda x: x.update(equityUsd=float("inf"))), "NONFINITE_JSON_NUMBER"),
        ("inconsistent DD", lambda d: mutate_object(d, LEDGER, lambda x: x["state"]["runners"]["FET"].update(maximumDd=-.1)), "RUNNER_DD_INCONSISTENT"),
        ("authority true", lambda d: mutate_object(d, first_binding, lambda x: x.update(orderAuthority=True)), "BINDING_FLAGS_NOT_FALSE"),
        ("false as zero", lambda d: mutate_object(d, first_binding, lambda x: x.update(resetsAccounting=0)), "BINDING_FLAGS_NOT_FALSE"),
        ("reset true", lambda d: mutate_object(d, first_binding, lambda x: x.update(resetsAccounting=True)), "BINDING_FLAGS_NOT_FALSE"),
        ("boolean binding time", lambda d: mutate_object(d, first_binding, lambda x: x.update(baselineAt=True)), "BINDING_TIME_INVALID"),
        ("binding runtime", lambda d: mutate_object(d, first_binding, lambda x: x.update(runtimeSha="d" * 40)), "BINDING_CONTEXT_MISMATCH"),
        ("binding source", lambda d: mutate_object(d, first_binding, lambda x: x.update(accountingSourceSha="d" * 40)), "BINDING_SOURCE_MISMATCH"),
        ("binding goal", lambda d: mutate_object(d, first_binding, lambda x: x.update(ownerGoalId="other")), "BINDING_GOAL_MISMATCH"),
        ("boolean counts", lambda d: mutate_object(d, LEDGER, lambda x: x["liveEvidence"].update(ownedFills=True)), "LIVE_COUNTS_INVALID"),
        ("writer identity", lambda d: d["writerService"]["properties"].update(MainPID="1"), "WRITER_STATE_MISMATCH"),
    ]
    cases = [("missing external pin", raw, "", "EXTERNAL_DISCOVERY_PIN_REQUIRED"),
             ("changed capture with old pin", raw + b" ", sha(raw), "DISCOVERY_SHA_MISMATCH")]
    for label, change, expected in tests:
        d = copy.deepcopy(base)
        change(d)
        data = encoded(d)
        cases.append((label, data, sha(data), expected))
    duplicate = raw.rstrip()[:-1] + b',"euid":0}'
    cases.append(("duplicate JSON key", duplicate, sha(duplicate), "DUPLICATE_JSON_KEY"))
    d = copy.deepcopy(base)
    record0 = d["exact"][0]
    duplicate = base64.b64decode(record0["rawBase64"]).rstrip()[:-1] + b',"historicalRunnerPnlCertified":false}'
    record0.update(rawBase64=base64.b64encode(duplicate).decode(), bytes=len(duplicate), sha256=sha(duplicate))
    data = encoded(d)
    cases.append(("duplicate original JSON key", data, sha(data), "DUPLICATE_JSON_KEY"))
    overflow = raw.replace(b'"euid":0', b'"euid":1e999')
    cases.append(("overflow JSON number", overflow, sha(overflow), "NONFINITE_JSON_NUMBER"))
    for label, data, pin, expected in cases:
        try:
            audit(data, pin)
        except AuditError as exc:
            require(str(exc) == expected, "SELF_TEST_WRONG_REJECTION:" + label)
        else:
            raise AuditError("SELF_TEST_ACCEPTED_INVALID:" + label)
    return {"schema": RESULT_SCHEMA, "status": "PASS", "syntheticOnly": True,
            "selfTestsPassed": len(cases) + 1, "selfTestsTotal": len(cases) + 1, **FLAGS}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--discovery", type=Path)
    mode.add_argument("--self-test", action="store_true")
    parser.add_argument("--expected-discovery-sha256", help="Independent, previously recorded capture digest; mandatory with --discovery")
    args = parser.parse_args()
    try:
        result = self_test() if args.self_test else audit(args.discovery.read_bytes(), args.expected_discovery_sha256)
    except (AuditError, OSError) as exc:
        result = {"schema": RESULT_SCHEMA, "status": "FAIL",
                  "reason": str(exc) if isinstance(exc, AuditError) else "DISCOVERY_READ_FAILED", **FLAGS}
    print(json.dumps(result, indent=2, sort_keys=True, allow_nan=False))
    return 0 if result["status"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())

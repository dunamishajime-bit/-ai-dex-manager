"""Switch only the one signed-GET accounting writer under the existing Root gate."""
import json
from pathlib import Path

import disdex_runner_scoped_order_enable as gate
from disdex_stable4_dd_operator_round_trip_repair import (
    OPERATOR_PROOF, quiesce_writer, restore_accounting, snapshot_accounting,
)
from disdex_stable4_dd_trade_window_repair import (
    ZERO, AccountingRollbackUnsettled, capture_preview, checked_release, pinned_unit,
    read_accounting_file, settled_account_lease, validate_continuity, writer_pid,
)
from disdex_stable4_dd_writer_repair import BASELINE, PROOF, RECOVERY, digest, root_bytes, save_previous_unit
from disdex_stable4_live_dd_prepare import BASE, STATE, UNIT, observe_writer, read_current_writer_unit, replace_writer_unit, require, run
from disdex_stable4_pinned_boot_restore import INSTALL, inspect_units, load_plan, verify_shared


PLAN = json.loads(r'''
{
  "schema": "disdex-stable4-dd-external-reconcile/v1",
  "accountingSourceSha": "2609d22c25e20ea048eb6eca5be477c88597ff9c",
  "previousWriterRuntimeSha": "a2ecd9fe5a03b9447e419fecde6e362c4f9d078e",
  "writerRuntimeSha": "942f7e7304bf3a1ed076f9e00acb353ad0a8910a",
  "v4RuntimeSha": "19a179afc7a882acf0d5fa12cf296520682a03bb",
  "manifestSha256": "67d2744dfadb3ba7f12f6a366e4c42fc0933a3c536cb59b2bee4ad8e7cd51920",
  "baselineSha256": "b1946a0bc7b17c8376cc1a012d990a7b99608703c710d4b599374741d46b6b35",
  "priorUnitSha256": "87de941ecfda188a7dd75b26e73685556d14b84a4c58aa576d1b864e7b225bae",
  "priorProofSha256": "92399b2eb53312560cd5d65616784ce8eb6b5447db6378e4141be88c599e74b9",
  "operatorProofSha256": "b98f71c9a3fbedccc77c1031728ac21fec08092ad2105675088874278086bf82",
  "bootPlanSha256": "9724ae733c97b51439c7f06f11674c965c11f281e503e6d8235c8b000f034f11",
  "holdSha256": "928a1c83b08c6445211639631ed69ccf7ea935741cb21786c41fc63e294322cf",
  "runnerSources": {
    "V52": {
      "sha": "64a5369cbfe56f1210702fac13254e6a200f7104",
      "runnerDd": "V52",
      "sources": {
        "lib/aster-v3-client.ts": "008a119adcabdaf49f5bbd828b053b651e3dc40cfe26327e749be6f81eb37ce8",
        "lib/stable4-live-preorder-dd.ts": "61c2536c9a276878787b19c958806e19296e587fa26fc07d7745b93a2783574a",
        "scripts/disdex_v52_aster_only_live_engine.py": "5279585cf55ff85dbde9d5102dec8a7e1aaf80b8670558d2a5d131a3c268f47f",
        "scripts/disdex_v52_aster_only_legacy_engine.py": "df0adba284c1aa3af26e6f8e06e4349c3155326831902abd4e6a469b1937fe9c",
        "scripts/disdex_v11eq_aster_only_live_engine.py": "b72cf362c2d4c043df75076030daeb9391928716a2d4a5abfb0b851224a6fb1f",
        "scripts/disdex_v13d_v11eq_stock_live_engine.py": "e10c741819072f9eb67d1cd69d6c95175c4be7512473a4a9acc45bef4125dc04",
        "scripts/disdex_stable4_preorder_bridge.py": "56302ee7e3bcacb3daa2c009ef204e04bd44b748f5be166fbe71b5b5ad97a16f",
        "scripts/disdex-stable4-python-order-preflight.ts": "ff25794d1c21414d1041f6e96c2b48a0d46bb48c9dd7eb4980c6f0e86a71c601"
      }
    },
    "PENGU_V8": {
      "sha": "9bbe86cd37e13a6f97200e925363c388d0ccaa0e",
      "runnerDd": "PENGU",
      "sources": {
        "lib/aster-v3-client.ts": "008a119adcabdaf49f5bbd828b053b651e3dc40cfe26327e749be6f81eb37ce8",
        "lib/stable4-live-preorder-dd.ts": "61c2536c9a276878787b19c958806e19296e587fa26fc07d7745b93a2783574a",
        "scripts/disdex-pengu-dual-ls-v2-live-runner.ts": "3336e8dc0a262c565537bf0655071e4201445a8571e30518870f31370b6d9c7d"
      }
    },
    "QUALITY102_CAUSAL_V1": {
      "sha": "6d877bdf1dcc2543e89ebbc43d56b1f539630001",
      "runnerDd": "Q102",
      "sources": {
        "lib/aster-v3-client.ts": "008a119adcabdaf49f5bbd828b053b651e3dc40cfe26327e749be6f81eb37ce8",
        "lib/stable4-live-preorder-dd.ts": "61c2536c9a276878787b19c958806e19296e587fa26fc07d7745b93a2783574a",
        "scripts/disdex-quality102-causal-v1-live-runner.ts": "2cfa8f90e201dbcd0aec96531f53ffbd12b136cbef525b7d93222f37aa802954"
      }
    },
    "FET_BRK48_RESIDUAL": {
      "sha": "b787a0a1e372cf3d1820bdd3d17d6c9c2caf51ba",
      "runnerDd": "FET",
      "sources": {
        "lib/aster-v3-client.ts": "008a119adcabdaf49f5bbd828b053b651e3dc40cfe26327e749be6f81eb37ce8",
        "lib/stable4-live-preorder-dd.ts": "61c2536c9a276878787b19c958806e19296e587fa26fc07d7745b93a2783574a",
        "scripts/disdex-fet-brk48-live-runner.ts": "dae38faa46d3c7908920be8f6641ab73b28f949f7a378ff595d7e2e1e0f0c5d6"
      }
    },
    "IDLE_PRIORITY_SHORT": {
      "sha": "ff2922f0fbd7857d861817bf24796e3a594e18cc",
      "runnerDd": "IDLE",
      "sources": {
        "lib/aster-v3-client.ts": "008a119adcabdaf49f5bbd828b053b651e3dc40cfe26327e749be6f81eb37ce8",
        "lib/stable4-live-preorder-dd.ts": "61c2536c9a276878787b19c958806e19296e587fa26fc07d7745b93a2783574a",
        "scripts/disdex-idle-priority-short-live-runner.ts": "6eb4a8a0f16dd45aab2cadefb040a128d6d9a2f492677e3fa74e09b3e16fd7f3"
      }
    },
    "HYPE_TREND_LONG": {
      "sha": "c5b94b99d83ceac8f64b37bddb6318f8008b50fe",
      "runnerDd": "HYPE",
      "sources": {
        "lib/aster-v3-client.ts": "008a119adcabdaf49f5bbd828b053b651e3dc40cfe26327e749be6f81eb37ce8",
        "lib/stable4-live-preorder-dd.ts": "1bc196f95f043543c5e923102674f14b6b2be88bab8b46387e3a2dcfe0ac1543",
        "scripts/disdex-hype-h48-native-live.ts": "948531661aa5f932cf40634c8f5d04e9b0db211c40fe7c17cb29de83727ca4bf"
      }
    },
    "V12_V4": {
      "sha": "19a179afc7a882acf0d5fa12cf296520682a03bb",
      "runnerDd": "V4",
      "sources": {
        "lib/aster-v3-client.ts": "008a119adcabdaf49f5bbd828b053b651e3dc40cfe26327e749be6f81eb37ce8",
        "lib/stable4-live-preorder-dd.ts": "1bc196f95f043543c5e923102674f14b6b2be88bab8b46387e3a2dcfe0ac1543",
        "scripts/v12-v4-production-runner.ts": "5b8bbd9cf0d67f37ff557a843247e1e3e9a6d6f158654708b69f8f72307f0a76"
      }
    }
  }
}
''')


def verify_attested_runners(plan, hold_snapshot):
    boot_path = INSTALL / "plan.json"
    fixed = (
        (hold_snapshot()[0], "holdSha256"),
        (root_bytes(boot_path, 0o444), "bootPlanSha256"),
        (root_bytes(BASELINE, 0o440, gid=1000), "baselineSha256"),
        (root_bytes(PROOF, 0o444), "priorProofSha256"),
        (root_bytes(OPERATOR_PROOF, 0o444), "operatorProofSha256"),
    )
    for raw, field in fixed:
        require(digest(raw) == plan[field], "DD_EXTERNAL_FIXED_STATE_CHANGED:" + field)
    boot = load_plan(boot_path)
    verify_shared(boot)
    states = inspect_units(boot)
    require(set(states) == set(plan["runnerSources"]), "DD_EXTERNAL_RUNNER_COVERAGE_CHANGED")
    pids = {}
    for row in boot["runners"]:
        scope = row["scope"]
        checked = plan["runnerSources"][scope]
        state = states[scope]
        pid = int(state["MainPID"])
        release = BASE / row["sha"]
        require(row["sha"] == checked["sha"] and release.resolve() == release
                and state["ActiveState"] == "active" and state["SubState"] == "running" and pid > 0,
                "DD_EXTERNAL_RUNNER_IDENTITY_CHANGED:" + scope)
        for path, sha in checked["sources"].items():
            source = release / path
            group = source.lstat().st_gid
            require(source.resolve() == source and group in (0, 1000)
                    and digest(root_bytes(source, 0o444, gid=group)) == sha,
                    "DD_EXTERNAL_RUNNER_SOURCE_CHANGED:" + scope)
        process = Path("/proc") / str(pid)
        env = dict(kv.split(b"=", 1) for kv in (process / "environ").read_bytes().split(b"\0") if b"=" in kv)
        runtime = env.get(b"DISDEX_RELEASE_SHA") or env.get(b"DISDEX_RUNTIME_COMMIT_SHA")
        default_intents = str(STATE / "intents.jsonl").encode("ascii")
        require((process / "cwd").resolve() == release and runtime == row["sha"].encode("ascii")
                and env.get(b"DISDEX_STABLE4_DD_PREORDER_REQUIRED") == b"true"
                and env.get(b"DISDEX_STABLE4_DD_RUNNER") == checked["runnerDd"].encode("ascii")
                and (env.get(b"DISDEX_STABLE4_INTENT_PATH") or default_intents) == default_intents,
                "DD_EXTERNAL_RUNNER_INTENT_NOT_ATTESTED:" + scope)
        pids[scope] = (pid, state["NRestarts"], state["OrderPermitCurrent"])
    return pids


def verify_rollback_accounting(originals):
    original = json.loads(originals[STATE / "private-book.json"][1])
    current = json.loads(read_accounting_file("private-book.json"))
    require(all(current[key] == original[key] for key in ("orders", "fills", "income")),
            "DD_EXTERNAL_ROLLBACK_NEW_ACCOUNT_ACTIVITY")


def install_external_reconciliation(plan, hold_snapshot, run_id, *, preview, reauthorize):
    require(plan == PLAN, "DD_EXTERNAL_EXACT_PLAN_REQUIRED")
    release = checked_release(plan, additional_sources=(
        "lib/stable4-live-external-order.ts", "lib/stable4-live-manual-roundtrip.ts",
        "lib/disdex-runner-cumulative-dd.ts",
    ))
    old_runtime = plan["previousWriterRuntimeSha"]
    before = read_current_writer_unit()
    require(before == pinned_unit(old_runtime) and digest(before) == plan["priorUnitSha256"],
            "DD_EXTERNAL_PRIOR_WRITER_CHANGED")
    before_pid = writer_pid(old_runtime)
    runners = verify_attested_runners(plan, hold_snapshot)
    diagnostic = BASE / plan["v4RuntimeSha"]

    def witness():
        require(verify_attested_runners(plan, hold_snapshot) == runners,
                "DD_EXTERNAL_RUNNER_PROCESS_CHANGED")
        require(read_current_writer_unit() == before and writer_pid(old_runtime) == before_pid,
                "DD_EXTERNAL_PRIOR_WRITER_CHANGED")
        return gate._safe_flat_get(diagnostic)

    def prepare():
        gate.wait_for_aster_rate_budget_quiet()
        report = capture_preview(release, operator_proof=root_bytes(OPERATOR_PROOF, 0o444),
                                 external_reconcile=True)
        require(report.get("historicalExternalOrdersVerified") == 2 and report.get("externalFills") == 0,
                "DD_EXTERNAL_SIGNED_PREVIEW_UNVERIFIED")
        return report

    def distinct(reads):
        require(len({row["observedAt"] for row in reads}) == 3, "DD_EXTERNAL_VENUE_READS_NOT_DISTINCT")

    if preview:
        marks = [witness(), witness()]
        prepare()
        marks.append(witness())
        distinct(marks)
        return {"status": "DD_EXTERNAL_RECONCILIATION_PREFLIGHT_PASS", "writerRuntimeSha": release.name,
                "historicalExternalOrdersVerified": 2, "runnerCoverage": len(runners), "signedGets": 3, **ZERO}

    after = pinned_unit(release.name)
    with settled_account_lease(run_id, source=plan["v4RuntimeSha"]) as lease:
        marks = [witness()]
        prepare()
        marks.append(witness())
        lease.assert_held()
        reauthorize()
        save_previous_unit(before, run_id)
        archive = RECOVERY / run_id / "accounting"
        archive.mkdir(mode=0o700)
        accounting = None
        try:
            quiesce_writer()
            lease.assert_held()
            require(verify_attested_runners(plan, hold_snapshot) == runners, "DD_EXTERNAL_RUNNER_PROCESS_CHANGED")
            accounting = snapshot_accounting(archive)
            previous = json.loads(accounting[STATE / "dd-ledger.json"][1])
            require(previous["liveEvidence"]["status"] == "RECONCILED", "DD_EXTERNAL_BASELINE_NOT_RECONCILED")
            replace_writer_unit(before, after)
            run("/usr/bin/systemctl", "daemon-reload")
            run("/usr/bin/systemctl", "start", UNIT)
            pid = writer_pid(release.name)
            restarts, processing = observe_writer(plan["accountingSourceSha"], pid)
            mark = json.loads(read_accounting_file("dd-ledger.json"))
            validate_continuity(previous["state"], mark["state"])
            require(previous["liveEvidence"]["baselineAt"] == mark["liveEvidence"]["baselineAt"]
                    and previous["state"]["updatedAt"] < mark["liveEvidence"]["externalReconciliationSince"] <= processing[0]
                    and mark["liveEvidence"]["externalFills"] == 0
                    and mark["liveEvidence"]["operatorFills"] == previous["liveEvidence"]["operatorFills"],
                    "DD_EXTERNAL_SIGNED_CHECKPOINT_NOT_ARMED")
            marks.append(gate._safe_flat_get(diagnostic))
            distinct(marks)
            lease.assert_held()
            require(verify_attested_runners(plan, hold_snapshot) == runners
                    and writer_pid(release.name) == pid and read_current_writer_unit() == after,
                    "DD_EXTERNAL_VERIFIED_RUNTIME_CHANGED")
            reauthorize()
        except BaseException:
            try:
                quiesce_writer()
                require(verify_attested_runners(plan, hold_snapshot) == runners,
                        "DD_EXTERNAL_ROLLBACK_RUNNER_CHANGED")
                gate._safe_flat_get(diagnostic)
                installed = read_current_writer_unit()
                require(installed in (before, after), "DD_EXTERNAL_ROLLBACK_UNIT_CHANGED")
                if accounting is not None:
                    verify_rollback_accounting(accounting)
                    restore_accounting(archive, accounting)
                if installed == after:
                    replace_writer_unit(after, before)
                run("/usr/bin/systemctl", "daemon-reload")
                run("/usr/bin/systemctl", "start", UNIT)
                old_pid = writer_pid(old_runtime)
                observe_writer(plan["accountingSourceSha"], old_pid)
            except BaseException as error:
                raise AccountingRollbackUnsettled("DD_EXTERNAL_ROLLBACK_UNSETTLED") from error
            raise

    return {"status": "DD_EXTERNAL_RECONCILIATION_COMMITTED", "writerRuntimeSha": release.name,
            "writerPid": pid, "nRestarts": restarts, "processingTimes": processing,
            "externalReconciliationSince": mark["liveEvidence"]["externalReconciliationSince"],
            "historicalExternalOrdersVerified": 2, "runnerCoverage": len(runners),
            "holdSha256": plan["holdSha256"], "signedGets": 3, **ZERO}

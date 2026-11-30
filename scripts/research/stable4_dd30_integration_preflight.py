"""Validate the monitor-only STABLE4 integration preflight evidence."""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any


SHA40 = re.compile(r"^[0-9a-f]{40}$")
SHA64 = re.compile(r"^[0-9a-f]{64}$")


def build_preflight(evidence: dict[str, Any]) -> dict[str, Any]:
    target_sha = str(evidence.get("targetSha", ""))
    goal_sha = str(evidence.get("goalPlanSha256", ""))
    execution_sha = str(evidence.get("executionPlanSha256", ""))
    if not SHA40.fullmatch(target_sha):
        raise ValueError("TARGET_SHA_INVALID")
    if not SHA64.fullmatch(goal_sha) or not SHA64.fullmatch(execution_sha):
        raise ValueError("PLAN_SHA_INVALID")
    if evidence.get("ordersEnabled") is not False:
        raise ValueError("ORDERS_MUST_REMAIN_DISABLED")
    counters = {
        "orders": int(evidence.get("orders", 0)),
        "cancels": int(evidence.get("cancels", 0)),
        "positionChanges": int(evidence.get("positionChanges", 0)),
    }
    if any(value != 0 for value in counters.values()):
        raise ValueError("MUTATION_COUNTER_NONZERO")
    hold = evidence.get("globalHold") or {}
    if hold.get("active") is not True:
        raise ValueError("GLOBAL_HOLD_NOT_ACTIVE")
    digest_unchanged = hold.get("digestBefore") == hold.get("digestAfter")
    if not digest_unchanged:
        raise ValueError("GLOBAL_HOLD_DIGEST_CHANGED")
    signed_gets = {"before": int(evidence.get("signedGetsBefore", 0)), "after": int(evidence.get("signedGetsAfter", 0))}
    cycles = int(evidence.get("postCutoverCycles", 0))
    shared_writer = evidence.get("sharedRiskSingleWriter") is True
    blockers = list(evidence.get("blockers") or [])
    safety = {
        "signedGetsAtLeast3": signed_gets["before"] >= 3 and signed_gets["after"] >= 3,
        "postCyclesAtLeast3": cycles >= 3,
        "sharedRiskSingleWriter": shared_writer,
        "globalHoldActive": True,
        "mutationCountersZero": True,
    }
    execute_eligible = not blockers and all(safety.values())
    return {
        "schema": "stable4-dd30-integration-preflight/v1",
        "status": "PASS" if execute_eligible else "BLOCKED",
        "targetSha": target_sha,
        "goalPlanSha256": goal_sha,
        "executionPlanSha256": execution_sha,
        "ciRunId": str(evidence.get("ciRunId", "")),
        "ordersEnabled": False,
        "orderAuthority": False,
        "executeEligible": execute_eligible,
        "globalHold": {"active": True, "digestUnchanged": digest_unchanged},
        "signedGets": signed_gets,
        "postCutoverCycles": cycles,
        "mutationCounters": counters,
        "safety": safety,
        "blockers": blockers,
        "formalWorkflow": {"mode": "preflight", "executed": False, "reason": "Candidate is not a master release and certification blockers remain."},
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--evidence", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    evidence = json.loads(args.evidence.read_text(encoding="utf-8"))
    payload = build_preflight(evidence)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()


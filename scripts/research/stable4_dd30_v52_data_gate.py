"""Classify V52 market-data evidence without treating Yahoo as native L2."""
from __future__ import annotations

from typing import Any


def evaluate(inventory: dict[str, Any]) -> dict[str, Any]:
    verified = int(inventory.get("verifiedRows", 0))
    unavailable = int(inventory.get("unavailableRows", 0))
    native = inventory.get("nativeL2Certified") is True
    blockers = []
    if verified < 1:
        blockers.append("V52_NO_VERIFIED_ROWS")
    if unavailable:
        blockers.append("V52_NATIVE_HISTORY_INCOMPLETE")
    if not native:
        blockers.append("V52_YAHOO_REFERENCE_ONLY")
    return {
        "schema": "stable4-v52-data-gate/v1",
        "status": "BLOCKED" if blockers else "ELIGIBLE_FOR_FORMAL_REVIEW",
        "verifiedRows": verified,
        "unavailableRows": unavailable,
        "nativeL2Certified": native,
        "referenceModel": inventory.get("referenceModel", "UNKNOWN"),
        "blockers": blockers,
        "orderAuthority": False,
    }



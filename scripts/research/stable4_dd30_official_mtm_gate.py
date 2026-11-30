"""Fail-closed gate for official MTM evidence.

It validates metadata only; it never fetches private exchange data and never
prints trade identifiers. A byte-hashed export without independent owner
attestation remains uncertified.
"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any


def exact_decimal_id(value: Any) -> str:
    if isinstance(value, bool) or not isinstance(value, (str, int)) or not re.fullmatch(r"[0-9]+", str(value)):
        raise ValueError("MTM_ID_NOT_EXACT_DECIMAL")
    return str(value)


def evaluate(record: dict[str, Any]) -> dict[str, Any]:
    blockers: list[str] = []
    if record.get("schema") != "stable4-official-mtm-attestation/v1":
        blockers.append("MTM_SCHEMA_INVALID")
    if record.get("signedWireProof") is not True:
        blockers.append("MTM_SIGNED_WIRE_PROOF_MISSING")
    if record.get("ownerCertified") is not True:
        blockers.append("MTM_OWNER_CERTIFICATION_MISSING")
    if record.get("completeHistory") is not True:
        blockers.append("MTM_COMPLETE_HISTORY_UNPROVEN")
    rows = record.get("rows")
    if not isinstance(rows, list) or not rows:
        blockers.append("MTM_ROWS_MISSING")
    else:
        for row in rows:
            if not isinstance(row, dict):
                blockers.append("MTM_ROW_INVALID")
                break
            try:
                exact_decimal_id(row.get("tradeId"))
                exact_decimal_id(row.get("orderId"))
            except ValueError as exc:
                blockers.append(str(exc))
                break
            if row.get("ownerVerified") is not True:
                blockers.append("MTM_ROW_OWNER_UNVERIFIED")
                break
    return {
        "schema": "stable4-official-mtm-gate/v1",
        "status": "BLOCKED" if blockers else "ELIGIBLE_FOR_FORMAL_MTM_REVIEW",
        "blockers": sorted(set(blockers)),
        "ownerCertified": record.get("ownerCertified") is True and not blockers,
        "mtmCertified": False,
        "orderAuthority": False,
        "rowsReviewed": len(rows) if isinstance(rows, list) else 0,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = evaluate(json.loads(args.input.read_text(encoding="utf-8")))
    args.output.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(result["status"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())



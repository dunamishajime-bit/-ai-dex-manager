"""Validate consolidated annual/synthetic evidence reports."""
from __future__ import annotations

from typing import Any


def validate_report(report: dict[str, Any], kind: str) -> dict[str, Any]:
    expected_schema = f"stable4-dd30-{kind}-report/v1"
    if report.get("schema") != expected_schema:
        raise ValueError("REPORT_SCHEMA_INVALID")
    if report.get("period") != {"start": "2025-10-01T00:00:00Z", "endExclusive": "2026-10-01T00:00:00Z"}:
        raise ValueError("REPORT_PERIOD_INVALID")
    if report.get("orderAuthority") is not False:
        raise ValueError("REPORT_ORDER_AUTHORITY_MUST_BE_FALSE")
    if report.get("fullNativeSevenRunnerBt") is not False:
        raise ValueError("REPORT_NATIVE_CERTIFICATION_OVERCLAIM")
    if report.get("officialMtmCertified") is not False:
        raise ValueError("REPORT_MTM_CERTIFICATION_OVERCLAIM")
    if report.get("releaseRecommended") is not False:
        raise ValueError("REPORT_RELEASE_RECOMMENDATION_OVERCLAIM")
    return {"schema": "stable4-dd30-report-gate/v1", "kind": kind, "status": "REVIEW_ONLY", "orderAuthority": False, "releaseRecommended": False, "blockers": list(report.get("blockers", []))}



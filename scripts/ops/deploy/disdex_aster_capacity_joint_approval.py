"""Check both existing purposes against the same exact production cutover."""
from pathlib import Path

from disdex_owner_approval import verify
import disdex_runner_scoped_order_enable as gate


BUNDLE_GOAL = "5b5c4f17-c6ea-4d3d-9c66-69c4986b6a89"
HYPE_GOAL = "fad5580d-30b1-454d-a750-57cc61d1622b"
PUBLIC_KEY = Path("/var/lib/disdex/unified-deploy/owner-approval-public.pem")
NONCES = Path("/var/lib/disdex/unified-deploy/nonces")


def _charter(kind, operation, scope, *, strategy=None):
    value = {
        "schema": "disdex-owner-purpose-campaign/v1",
        "kind": kind, "operation": operation, "scope": scope, "subject": scope,
        "ordersEnabled": True, "target": gate.DEPLOYMENT_TARGET,
        "safeguardProfile": "FAIL_CLOSED_SIGNED_ROOT_V1",
    }
    if strategy is not None:
        value["strategyId"] = strategy
    return {**value, "fingerprint": gate.sha256(gate.canonical(value))}


CHARTERS = {
    BUNDLE_GOAL: _charter("RESTORE_RUNNER_LIVE", gate.BUNDLE_OPERATION, gate.BUNDLE_SCOPE),
    HYPE_GOAL: _charter("SWITCH_STRATEGY_LOGIC", "HYPE_STABLE4_H48_STOP8_LIVE", "HYPE_TREND_LONG",
                        strategy="H48_R4_RESIDENT_STOP8"),
}


def authorize_joint_cutover(rows, tokens, *, candidate, execution_digest, campaign_digests, run, ci, now,
                           consume=False):
    """Verify both nonces without consuming either until the final readiness checks pass.

    The caller supplies the trusted approval-store snapshot and the exact
    verified workflow plan. No trade authority is published by this check.
    """
    gate.require(CHARTERS.keys() == tokens.keys() == campaign_digests.keys(), "CAPACITY_JOINT_GOAL_SET_INVALID")
    gate.require(gate.SHA_RE.fullmatch(candidate) and gate.SHA256_RE.fullmatch(execution_digest)
                 and gate.RUN_ID_RE.fullmatch(run) and gate.RUN_ID_RE.fullmatch(ci)
                 and all(gate.SHA256_RE.fullmatch(digest) for digest in campaign_digests.values()),
                 "CAPACITY_JOINT_PLAN_IDENTITY_INVALID")
    claims = {}
    for goal, charter in CHARTERS.items():
        scope = charter["scope"]
        matches = [row for row in rows if isinstance(row, dict) and row.get("id") == goal]
        gate.require(len(matches) == 1, "CAPACITY_JOINT_GOAL_NOT_UNIQUE:" + scope)
        row = matches[0]
        gate.require(row.get("goal") == charter and row.get("operation") == charter["operation"]
                     and row.get("scope") == scope and row.get("ordersEnabled") is True
                     and row.get("requestActor") == gate.OWNER and row.get("status") == "DISPATCHED",
                     "CAPACITY_JOINT_GOAL_MISMATCH:" + scope)
        claim = row.get("goalActiveClaim")
        gate.require(isinstance(claim, dict) and claim.get("runId") == run and claim.get("ciRunId") == ci
                     and claim.get("candidateSha") == candidate and claim.get("planSha256") == campaign_digests[goal]
                     and claim.get("ordersEnabled") is True, "CAPACITY_JOINT_CLAIM_MISMATCH:" + scope)
        created, approved, claimed = row.get("createdAt"), row.get("approvedAt"), claim.get("claimedAt")
        gate.require(all(type(value) is int for value in (created, approved, claimed, now))
                     and 0 < created <= approved <= claimed <= now and now - claimed <= 300_000,
                     "CAPACITY_JOINT_CLAIM_STALE:" + scope)
        claims[goal] = claimed

    gate.root_immutable(PUBLIC_KEY)

    def check(goal, nonce_dir):
        return verify(tokens[goal], PUBLIC_KEY, gate.REPO, candidate, CHARTERS[goal]["scope"], gate.OWNER,
                      execution_digest, now=now // 1_000, orders_enabled=True, nonce_dir=nonce_dir)

    payloads = {goal: check(goal, None) for goal in CHARTERS}
    gate.require(len({value["nonce"] for value in payloads.values()}) == len(CHARTERS),
                 "CAPACITY_JOINT_TOKEN_NONCES_NOT_DISTINCT")
    for goal, payload in payloads.items():
        gate.require(payload["issuedAt"] >= claims[goal] // 1_000,
                     "CAPACITY_JOINT_TOKEN_PREDATES_CLAIM:" + CHARTERS[goal]["scope"])
    if consume:
        for goal, payload in payloads.items():
            gate.require(check(goal, NONCES) == payload, "CAPACITY_JOINT_TOKEN_CHANGED")
    return {goal: gate.sha256(payload["nonce"].encode("ascii")) for goal, payload in payloads.items()}

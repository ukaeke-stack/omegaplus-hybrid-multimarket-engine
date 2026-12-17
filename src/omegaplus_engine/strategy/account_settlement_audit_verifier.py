"""Account-scoped reader/verifier for persisted consensus settlement audits.

This verifier checks the immutable account ledger against the active source trust
policy and fixture binding. It does not independently re-authenticate provider
payloads; that remains the responsibility of the authenticated ingestion path.
"""
from __future__ import annotations

from datetime import datetime
import hashlib
import json
import re
from typing import Any

from omegaplus_engine.data.results_verification import ResultSourceTrustPolicy


_SHA256 = re.compile(r"sha256:[0-9a-f]{64}\\Z")


def _timestamp(value: object, field: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise PermissionError(f"{field} is missing")
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError as exc:
        raise PermissionError(f"{field} is malformed") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise PermissionError(f"{field} must be timezone-aware")
    return parsed


def _fingerprint(value: object, field: str) -> str:
    if not isinstance(value, str) or _SHA256.fullmatch(value) is None:
        raise PermissionError(f"{field} must be a sha256 fingerprint")
    return value


class AccountSettlementAuditVerifier:
    """Verify exact account-scoped audit rows against the active trust policy."""

    def __init__(self, *, ledger: object, policy: ResultSourceTrustPolicy) -> None:
        if not callable(getattr(ledger, "list_verified_settlements_for_account", None)):
            raise ValueError("ledger must expose account-scoped settlement listing")
        if not callable(getattr(ledger, "get_fixture_binding_for_account", None)):
            raise ValueError("ledger must expose account-scoped fixture binding lookup")
        if not isinstance(policy, ResultSourceTrustPolicy):
            raise ValueError("policy must be a ResultSourceTrustPolicy")
        self.ledger = ledger
        self.policy = policy

    def verify_account_settlements(
        self, *, account_id: str, market_id: str, candidate_id: str,
        settlement_evidence: list[dict[str, Any]],
    ) -> dict[str, Any]:
        for name, value in (("account_id", account_id), ("market_id", market_id),
                            ("candidate_id", candidate_id)):
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{name} must be non-empty")
        account, market, candidate = account_id.strip(), market_id.strip(), candidate_id.strip()
        if market != "over_2_5":
            raise PermissionError("account audit verifier only supports Over 2.5")
        if not isinstance(settlement_evidence, list) or any(
            not isinstance(item, dict) for item in settlement_evidence
        ):
            raise ValueError("settlement_evidence must be a list of objects")

        rows = self.ledger.list_verified_settlements_for_account(account, market, candidate)
        by_pair = {}
        for row in rows:
            pair = (row.get("settlement_id"), row.get("forecast_id"))
            if not all(isinstance(v, str) and v for v in pair) or pair in by_pair:
                raise PermissionError("persisted account audit contains invalid or duplicate identities")
            by_pair[pair] = row
        requested_pairs = []
        for item in settlement_evidence:
            pair = (item.get("settlement_id"), item.get("forecast_id"))
            if not all(isinstance(v, str) and v for v in pair):
                raise PermissionError("requested report evidence has incomplete identities")
            requested_pairs.append(pair)
        if len(requested_pairs) != len(set(requested_pairs)):
            raise PermissionError("requested report evidence contains duplicate settlements")
        if set(requested_pairs) != set(by_pair):
            raise PermissionError("requested report evidence does not exactly match account audit rows")

        proofs = []
        canonical_audit_rows = []
        for settlement_id, forecast_id in sorted(requested_pairs):
            row = by_pair[(settlement_id, forecast_id)]
            goals = (row.get("home_goals"), row.get("away_goals"))
            if any(isinstance(v, bool) or not isinstance(v, int) or v < 0 for v in goals):
                raise PermissionError("persisted full-time score is invalid")
            expected_outcome = int(sum(goals) >= 3)
            if row.get("outcome") != expected_outcome:
                raise PermissionError("persisted Over 2.5 outcome does not match full-time score")
            settled = _timestamp(row.get("settled_at_utc"), "settled_at_utc")
            retrieved = _timestamp(row.get("retrieved_at_utc"), "retrieved_at_utc")
            if retrieved < settled:
                raise PermissionError("result retrieval timestamp precedes settlement timestamp")

            try:
                provenance = json.loads(row.get("source_provenance"))
            except (TypeError, json.JSONDecodeError) as exc:
                raise PermissionError("settlement provenance is not valid JSON") from exc
            if not isinstance(provenance, dict) or provenance.get("schema") != "account-result-consensus-v1":
                raise PermissionError("settlement provenance schema is unsupported")
            if provenance.get("account_id") != account or provenance.get("forecast_id") != forecast_id:
                raise PermissionError("settlement provenance account or forecast scope mismatch")
            if provenance.get("final_status") != "FT":
                raise PermissionError("settlement provenance does not establish full-time status")
            if provenance.get("policy_version") != self.policy.policy_version:
                raise PermissionError("settlement provenance policy version does not match active policy")
            consensus = _fingerprint(provenance.get("consensus_fingerprint"), "consensus_fingerprint")

            binding = self.ledger.get_fixture_binding_for_account(account, forecast_id)
            if binding is None:
                raise PermissionError("account fixture binding is missing")
            binding_fp = _fingerprint(binding.get("binding_fingerprint"), "binding_fingerprint")
            if provenance.get("fixture_binding_fingerprint") != binding_fp:
                raise PermissionError("settlement provenance fixture binding fingerprint mismatch")
            if provenance.get("canonical_match_id") != binding.get("canonical_match_id"):
                raise PermissionError("settlement provenance canonical fixture mismatch")

            sources = provenance.get("verified_source_ids")
            groups = provenance.get("independence_group_ids")
            hashes = provenance.get("provider_payload_sha256")
            if (not isinstance(sources, list) or not sources
                or any(not isinstance(s, str) or not s for s in sources)
                or len(sources) != len(set(sources))):
                raise PermissionError("settlement source IDs are missing or duplicated")
            if (not isinstance(groups, list) or len(groups) != len(sources)
                or any(not isinstance(g, str) or not g for g in groups)
                or len(groups) != len(set(groups))):
                raise PermissionError("settlement independence groups are missing or duplicated")
            if len(sources) < self.policy.minimum_independent_sources:
                raise PermissionError("settlement has too few independent sources")
            if set(sources) - self.policy.trusted_source_ids:
                raise PermissionError("settlement contains a source not trusted by active policy")
            expected_groups = [self.policy.source_independence_groups[s] for s in sources]
            if len(expected_groups) != len(set(expected_groups)) or set(groups) != set(expected_groups):
                raise PermissionError("settlement source independence groups do not match active policy")
            if (not isinstance(hashes, list) or len(hashes) != len(sources)
                or any(_SHA256.fullmatch(h) is None for h in hashes)
                or len(hashes) != len(set(hashes))):
                raise PermissionError("provider payload hashes are missing, invalid, or duplicated")

            expected_settlement_id = "acctset-" + hashlib.sha256(
                f"{account}\\0{forecast_id}\\0{consensus}".encode("utf-8")
            ).hexdigest()
            if settlement_id != expected_settlement_id:
                raise PermissionError("settlement ID does not match its account consensus fingerprint")

            audit_event = {
                "settlement_id": settlement_id, "account_id": account,
                "forecast_id": forecast_id, "market_id": market,
                "candidate_id": candidate, "home_goals": goals[0],
                "away_goals": goals[1], "outcome": expected_outcome,
                "source_provenance": provenance,
                "settled_at_utc": row["settled_at_utc"],
                "retrieved_at_utc": row["retrieved_at_utc"],
            }
            event_fp = "sha256:" + hashlib.sha256(
                json.dumps(audit_event, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
            ).hexdigest()
            proofs.append({
                "settlement_id": settlement_id, "forecast_id": forecast_id,
                "account_id": account, "market_id": market, "candidate_id": candidate,
                "home_goals": goals[0], "away_goals": goals[1],
                "outcome": expected_outcome, "verification": "verified",
                "audit_event_fingerprint": event_fp,
                "verified_source_ids": sorted(sources),
                "independence_group_ids": sorted(groups),
                "policy_version": self.policy.policy_version,
                "consensus_fingerprint": consensus,
            })
            canonical_audit_rows.append(audit_event)

        audit_fingerprint = "sha256:" + hashlib.sha256(
            json.dumps(canonical_audit_rows, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
        ).hexdigest()
        return {
            "status": "verified_audit_backed",
            "audit_fingerprint": audit_fingerprint,
            "verified_settlements": proofs,
        }

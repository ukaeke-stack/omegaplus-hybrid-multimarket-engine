"""Convert audit-verified account settlements into chronological binary forecasts.

This adapter accepts only the explicit proof object returned by
AccountSettlementAuditVerifier. It does not infer trust from provenance strings,
hashes, or settlement presence alone.
"""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
from typing import Mapping

from omegaplus_engine.strategy.account_forecast_ledger import AccountScopedForecastLedger
from omegaplus_engine.strategy.account_settlement_audit_verifier import AccountSettlementAuditVerifier
from omegaplus_engine.strategy.market_metrics import BinaryForecast


def _timestamp(value: object, field: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a non-empty ISO-8601 timestamp")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"{field} must be a valid ISO-8601 timestamp") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    return parsed.astimezone(timezone.utc)


def build_verified_account_binary_forecasts(
    ledger: AccountScopedForecastLedger,
    verifier: AccountSettlementAuditVerifier,
    *,
    account_id: str,
    market_id: str,
    candidate_id: str,
    settlement_evidence: list[dict],
    fold_assignments: Mapping[str, str],
) -> tuple[BinaryForecast, ...]:
    """Build one model's BinaryForecast rows from audit-verified settlements.

    fold_assignments is an immutable-by-convention, caller-predeclared mapping
    from canonical match ID to chronological fold ID. Missing assignments fail
    closed. The published forecast payload must contain model_fingerprint and
    probability; kickoff comes from the reviewed fixture binding.
    """
    if not isinstance(ledger, AccountScopedForecastLedger):
        raise ValueError("ledger must be an AccountScopedForecastLedger")
    if not isinstance(verifier, AccountSettlementAuditVerifier):
        raise ValueError("verifier must be an AccountSettlementAuditVerifier")
    if verifier.ledger is not ledger:
        raise PermissionError("audit verifier and adapter must use the exact same ledger instance")
    if market_id != "over_2_5":
        raise ValueError("verified account adapter currently supports over_2_5 only")
    if not isinstance(fold_assignments, Mapping) or not fold_assignments:
        raise ValueError("predeclared chronological fold_assignments are required")
    assignments: dict[str, str] = {}
    for match_id, fold_id in fold_assignments.items():
        if not isinstance(match_id, str) or not match_id.strip():
            raise ValueError("fold assignment match IDs must be non-empty")
        if not isinstance(fold_id, str) or not fold_id.strip():
            raise ValueError("fold assignment fold IDs must be non-empty")
        normalized_match_id = match_id.strip()
        if normalized_match_id in assignments:
            raise ValueError("fold assignment match IDs collide after whitespace normalization")
        assignments[normalized_match_id] = fold_id.strip()

    audit = verifier.verify_account_settlements(
        account_id=account_id,
        market_id=market_id,
        candidate_id=candidate_id,
        settlement_evidence=settlement_evidence,
    )
    if not isinstance(audit, dict) or audit.get("status") != "verified_audit_backed":
        raise PermissionError("settlement audit did not return verified_audit_backed status")
    proofs = audit.get("verified_settlements")
    if not isinstance(proofs, list) or not proofs:
        raise ValueError("no audit-verified settlements are available")
    forecast_ids = [row.get("forecast_id") for row in proofs if isinstance(row, dict)]
    if len(forecast_ids) != len(proofs) or len(set(forecast_ids)) != len(forecast_ids):
        raise ValueError("verified settlement proofs contain duplicate or malformed forecast IDs")

    result: list[BinaryForecast] = []
    for proof in proofs:
        if proof.get("verification") != "verified" or proof.get("account_id") != account_id:
            raise PermissionError("settlement proof is not verified for the requested account")
        if type(proof.get("outcome")) is not int or proof["outcome"] not in (0, 1):
            raise ValueError("verified settlement outcome must be an integer binary value")
        canonical_match_id = proof.get("canonical_match_id")
        if not isinstance(canonical_match_id, str) or canonical_match_id not in assignments:
            raise ValueError("settled fixture has no predeclared chronological fold assignment")

        published = ledger.get_published_forecast_for_account(account_id, proof["forecast_id"])
        if published is None:
            raise PermissionError("verified settlement has no published forecast in this account")
        if (published.get("market_id"), published.get("candidate_id")) != (market_id, candidate_id):
            raise PermissionError("published forecast market or candidate does not match the requested evaluation")
        payload = published.get("payload")
        if not isinstance(payload, dict):
            raise ValueError("published forecast payload is missing")
        try:
            canonical_payload = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)
        except (TypeError, ValueError) as exc:
            raise ValueError("published forecast payload is not canonical JSON") from exc
        payload_digest = hashlib.sha256(canonical_payload.encode()).hexdigest()
        if published.get("payload_sha256") != payload_digest:
            raise PermissionError("published forecast payload digest does not match its persisted digest")
        model_fingerprint = payload.get("model_fingerprint")
        probability = payload.get("probability")
        if not isinstance(model_fingerprint, str) or not model_fingerprint.strip():
            raise ValueError("published forecast must contain its exact model_fingerprint")
        if isinstance(probability, bool) or not isinstance(probability, (int, float)) or not 0.0 <= probability <= 1.0:
            raise ValueError("published forecast must contain a probability between zero and one")

        binding = ledger.get_fixture_binding_for_account(account_id, proof["forecast_id"])
        if not binding or binding.get("canonical_match_id") != canonical_match_id:
            raise PermissionError("reviewed fixture binding does not match the verified settlement")
        kickoff = _timestamp(binding.get("kickoff_utc"), "kickoff_utc")
        issued = _timestamp(published.get("published_at_utc"), "published_at_utc")
        result.append(BinaryForecast(
            match_id=canonical_match_id,
            market_id=market_id,
            kickoff_utc=kickoff,
            forecasted_at_utc=issued,
            probability=float(probability),
            outcome=bool(proof["outcome"]),
            model_fingerprint=model_fingerprint.strip(),
            fold_id=assignments[canonical_match_id],
        ))
    return tuple(sorted(result, key=lambda row: (row.kickoff_utc, row.match_id)))

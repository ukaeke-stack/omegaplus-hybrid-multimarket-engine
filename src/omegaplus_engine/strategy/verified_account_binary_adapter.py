"""Convert independently authenticated account settlements into binary forecasts."""
from __future__ import annotations
from datetime import datetime, timezone
from typing import Mapping, Sequence
from omegaplus_engine.strategy.account_final_result_evidence import AccountAuthenticatedFinalResult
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
    authenticated_results: Mapping[str, Sequence[AccountAuthenticatedFinalResult]],
    fold_assignments: Mapping[str, str],
) -> tuple[BinaryForecast, ...]:
    """Build candidate forecasts only after independent authenticated result re-verification."""
    if not isinstance(ledger, AccountScopedForecastLedger):
        raise ValueError("ledger must be an AccountScopedForecastLedger")
    if not isinstance(verifier, AccountSettlementAuditVerifier):
        raise ValueError("verifier must be an AccountSettlementAuditVerifier")
    if market_id != "over_2_5":
        raise ValueError("verified account adapter currently supports over_2_5 only")
    if not isinstance(fold_assignments, Mapping) or not fold_assignments:
        raise ValueError("predeclared chronological fold_assignments are required")
    assignments: dict[str, str] = {}
    for match_id, fold_id in fold_assignments.items():
        if not isinstance(match_id, str) or not match_id.strip() or not isinstance(fold_id, str) or not fold_id.strip():
            raise ValueError("fold assignment match IDs and fold IDs must be non-empty strings")
        if match_id.strip() in assignments:
            raise ValueError("duplicate normalized fold assignment match ID")
        assignments[match_id.strip()] = fold_id.strip()

    audit = verifier.verify_account_settlements(
        account_id=account_id, market_id=market_id, candidate_id=candidate_id,
        settlement_evidence=settlement_evidence, authenticated_results=authenticated_results,
    )
    if not isinstance(audit, dict) or audit.get("status") != "verified_audit_backed":
        raise PermissionError("settlement audit did not return verified_audit_backed status")
    proofs = audit.get("verified_settlements")
    if not isinstance(proofs, list) or not proofs:
        raise ValueError("no audit-verified settlements are available")
    forecast_ids = [row.get("forecast_id") for row in proofs if isinstance(row, dict)]
    if len(forecast_ids) != len(proofs) or len(set(forecast_ids)) != len(forecast_ids):
        raise ValueError("verified settlement proofs contain duplicate or malformed forecast IDs")

    result = []
    for proof in proofs:
        if proof.get("verification") != "verified" or proof.get("account_id") != account_id:
            raise PermissionError("settlement proof is not verified for the requested account")
        if proof.get("outcome") not in (0, 1):
            raise ValueError("verified settlement outcome must be binary")
        match_id = proof.get("canonical_match_id")
        if not isinstance(match_id, str) or match_id not in assignments:
            raise ValueError("settled fixture has no predeclared chronological fold assignment")
        published = ledger.get_published_forecast_for_account(account_id, proof["forecast_id"])
        if published is None:
            raise PermissionError("verified settlement has no published forecast in this account")
        payload = published.get("payload")
        if not isinstance(payload, dict):
            raise ValueError("published forecast payload is missing")
        fingerprint, probability = payload.get("model_fingerprint"), payload.get("probability")
        if not isinstance(fingerprint, str) or not fingerprint.strip():
            raise ValueError("published forecast must contain its exact model_fingerprint")
        if isinstance(probability, bool) or not isinstance(probability, (int, float)):
            raise ValueError("published forecast must contain a numeric probability")
        binding = ledger.get_fixture_binding_for_account(account_id, proof["forecast_id"])
        if not binding or binding.get("canonical_match_id") != match_id:
            raise PermissionError("reviewed fixture binding does not match the verified settlement")
        result.append(BinaryForecast(
            match_id=match_id, market_id=market_id,
            kickoff_utc=_timestamp(binding.get("kickoff_utc"), "kickoff_utc"),
            forecasted_at_utc=_timestamp(published.get("published_at_utc"), "published_at_utc"),
            probability=float(probability), outcome=bool(proof["outcome"]),
            model_fingerprint=fingerprint.strip(), fold_id=assignments[match_id],
        ))
    return tuple(sorted(result, key=lambda row: (row.kickoff_utc, row.match_id)))

"""Account-bound consensus settlement writer.

All result inputs must already have passed provider authentication and the
provider-specific final-result normalizer. This adapter binds them to the
immutable account fixture mapping, reconciles independent sources, and writes
only to the account-owned append-only audit ledger.
"""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
from typing import Iterable

from omegaplus_engine.data.results_verification import (
    ResultSourceTrustPolicy,
    reconcile_result_sources,
)
from omegaplus_engine.strategy.account_final_result_evidence import (
    AccountAuthenticatedFinalResult,
)


def _aware_utc(value: str, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a non-empty ISO-8601 timestamp")
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"{field} must be a valid ISO-8601 timestamp") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{field} must include a timezone")
    return parsed.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


class AccountBoundResultConsensusWriter:
    """Verify account-to-fixture mapping, reconcile results, then append audit."""

    def __init__(self, *, ledger: object, policy: ResultSourceTrustPolicy) -> None:
        required = ("get_fixture_binding_for_account", "record_verified_settlement")
        if any(not callable(getattr(ledger, name, None)) for name in required):
            raise ValueError("ledger must expose account-scoped fixture lookup and settlement writer")
        if not isinstance(policy, ResultSourceTrustPolicy):
            raise ValueError("policy must be a ResultSourceTrustPolicy")
        self.ledger = ledger
        self.policy = policy

    def settle_forecast(
        self,
        *,
        account_id: str,
        forecast_id: str,
        results: Iterable[AccountAuthenticatedFinalResult],
        settled_at_utc: str,
    ) -> dict[str, str]:
        if not isinstance(account_id, str) or not account_id.strip():
            raise ValueError("account_id must be non-empty")
        if not isinstance(forecast_id, str) or not forecast_id.strip():
            raise ValueError("forecast_id must be non-empty")
        account, forecast = account_id.strip(), forecast_id.strip()
        settled = _aware_utc(settled_at_utc, "settled_at_utc")

        # Exact account/forecast lookup: never search by forecast ID globally.
        binding = self.ledger.get_fixture_binding_for_account(account, forecast)
        if binding is None:
            raise PermissionError("no immutable fixture binding exists for this account forecast")
        expected = (
            binding["canonical_match_id"], binding["competition"],
            binding["home_team"], binding["away_team"],
            _aware_utc(binding["kickoff_utc"], "binding.kickoff_utc"),
        )

        evidence = tuple(results)
        if len(evidence) < self.policy.minimum_independent_sources:
            raise PermissionError("insufficient authenticated final-result sources")
        records = []
        payload_hashes = []
        for index, item in enumerate(evidence):
            if not isinstance(item, AccountAuthenticatedFinalResult):
                raise PermissionError(f"results[{index}] is not authenticated normalized final-result evidence")
            if item.final_status != "FT":
                raise PermissionError("only full-time results can be settled")
            identity = (
                item.canonical_match_id, item.competition, item.home_team,
                item.away_team, item.kickoff_utc.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
            )
            if identity != expected:
                raise PermissionError("provider result does not match this account's immutable fixture binding")
            record = item.match_record
            retrieved = record.retrieved_at_utc.astimezone(timezone.utc)
            settled_dt = datetime.fromisoformat(settled.replace("Z", "+00:00"))
            if retrieved < settled_dt:
                raise PermissionError("settlement timestamp cannot follow the authenticated result retrieval")
            records.append(record)
            payload_hashes.append(item.provider_payload.payload_sha256)

        if len(set(payload_hashes)) != len(payload_hashes):
            raise PermissionError("duplicate authenticated provider payloads are not independent evidence")
        consensus = reconcile_result_sources(records, self.policy)
        record = consensus.match_record
        provenance = {
            "schema": "account-result-consensus-v1",
            "account_id": account,
            "forecast_id": forecast,
            "fixture_binding_fingerprint": binding["binding_fingerprint"],
            "canonical_match_id": binding["canonical_match_id"],
            "policy_version": consensus.policy_version,
            "consensus_fingerprint": consensus.consensus_fingerprint,
            "verified_source_ids": list(consensus.source_ids),
            "independence_group_ids": list(consensus.independence_group_ids),
            "provider_payload_sha256": sorted(payload_hashes),
            "final_status": "FT",
        }
        provenance_json = json.dumps(provenance, sort_keys=True, separators=(",", ":"), allow_nan=False)
        settlement_id = "acctset-" + hashlib.sha256(
            f"{account}\0{forecast}\0{consensus.consensus_fingerprint}".encode("utf-8")
        ).hexdigest()
        result = self.ledger.record_verified_settlement(
            account,
            forecast,
            settlement_id,
            home_goals=record.home_goals,
            away_goals=record.away_goals,
            source_provenance=provenance_json,
            settled_at_utc=settled,
            retrieved_at_utc=max(
                item.match_record.retrieved_at_utc.astimezone(timezone.utc)
                for item in evidence
            ).isoformat().replace("+00:00", "Z"),
        )
        return {
            **result,
            "account_id": account,
            "forecast_id": forecast,
            "market_id": "over_2_5",
            "outcome": "win" if record.over_2_5 else "loss",
            "consensus_fingerprint": consensus.consensus_fingerprint,
            "policy_version": consensus.policy_version,
        }

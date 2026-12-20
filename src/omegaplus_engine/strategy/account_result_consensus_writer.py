"""Account-bound, independently sourced final-result settlement writer."""
from __future__ import annotations
from datetime import datetime, timezone
import hashlib, json
from omegaplus_engine.data.result_evidence import VerifiedResultPayload
from omegaplus_engine.data.results_verification import ResultSourceTrustPolicy, reconcile_result_sources
from omegaplus_engine.strategy.account_final_result_evidence import AccountAuthenticatedFinalResult

class AccountBoundResultConsensusWriter:
    def __init__(self, *, ledger, policy: ResultSourceTrustPolicy):
        if not isinstance(policy, ResultSourceTrustPolicy):
            raise ValueError("policy must be a ResultSourceTrustPolicy")
        if policy.source_independence_groups is None:
            raise ValueError("account settlement requires explicit source independence groups")
        self.ledger, self.policy = ledger, policy

    def settle_forecast(self, *, account_id: str, forecast_id: str, results, settled_at_utc: str):
        rows = tuple(results)
        if not rows or any(type(x) is not AccountAuthenticatedFinalResult for x in rows):
            raise PermissionError("all settlement inputs must be exact authenticated final-result instances")
        for item in rows:
            payload = item.provider_payload
            if type(payload) is not VerifiedResultPayload or not payload.has_valid_verification_seal():
                raise PermissionError("settlement input contains an unverified or modified provider payload")
            if item.match_record.source != payload.source_id:
                raise PermissionError("settlement record source does not match its verified payload")
        consensus = reconcile_result_sources([x.match_record for x in rows], self.policy)
        binding = self.ledger.get_fixture_binding_for_account(account_id, forecast_id)
        if not binding:
            raise PermissionError("forecast has no reviewed account-scoped fixture binding")
        record = consensus.match_record
        expected = (binding["canonical_match_id"], binding["competition"], binding["home_team"], binding["away_team"], binding["kickoff_utc"])
        actual = (record.match_id, record.competition, record.home_team, record.away_team, record.kickoff_utc.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"))
        expected = (*expected[:4], datetime.fromisoformat(expected[4].replace("Z", "+00:00")).astimezone(timezone.utc).isoformat().replace("+00:00", "Z"))
        if expected != actual:
            raise PermissionError("authenticated result does not match reviewed fixture binding")
        forecast = self.ledger.get_published_forecast_for_account(account_id, forecast_id)
        if forecast is None:
            raise PermissionError("forecast not found in requested account scope")
        market = forecast["market_id"]
        if market != "over_2_5":
            raise PermissionError("settlement writer only supports over_2_5")
        outcome = int(record.home_goals + record.away_goals >= 3)
        groups = self.policy.source_independence_groups
        group_ids = sorted({groups[s] for s in consensus.source_ids})
        if len(group_ids) < self.policy.minimum_independent_sources:
            raise PermissionError("insufficient independent source groups")
        provenance = {
            "verified_source_ids": list(consensus.source_ids),
            "independence_group_ids": group_ids,
            "consensus_fingerprint": consensus.consensus_fingerprint,
            "policy_version": self.policy.policy_version,
            "provider_payload_sha256": sorted(x.provider_payload.sha256 for x in rows),
            "verification_method": "hmac-sha256",
        }
        settlement_id = "settle-" + hashlib.sha256(f"{account_id}:{forecast_id}:{consensus.consensus_fingerprint}".encode()).hexdigest()[:24]
        stored = self.ledger.record_verified_settlement(
            account_id=account_id, settlement_id=settlement_id, forecast_id=forecast_id,
            market_id=market, candidate_id=forecast["candidate_id"],
            canonical_match_id=record.match_id, home_goals=record.home_goals,
            away_goals=record.away_goals, outcome=outcome, settled_at_utc=settled_at_utc,
            source_provenance=provenance,
            authenticated_evidence=tuple(x.provider_payload for x in rows),
        )
        return {"status":stored["status"],"settlement_id":settlement_id,"outcome":outcome}

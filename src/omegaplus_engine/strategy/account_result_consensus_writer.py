"""Write account-scoped settlements only after authenticated independent consensus."""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json

from omegaplus_engine.data.results_verification import ResultSourceTrustPolicy, reconcile_result_sources
from omegaplus_engine.strategy.account_final_result_evidence import AccountAuthenticatedFinalResult


class AccountBoundResultConsensusWriter:
    def __init__(self, *, ledger, policy: ResultSourceTrustPolicy, raw_evidence_store=None):
        if not isinstance(policy, ResultSourceTrustPolicy):
            raise ValueError("policy must be a ResultSourceTrustPolicy")
        self.ledger = ledger
        self.policy = policy
        self.raw_evidence_store = raw_evidence_store

    def settle_forecast(self, *, account_id: str, forecast_id: str, results: list[AccountAuthenticatedFinalResult],
                        settled_at_utc: str) -> dict[str, str]:
        if not isinstance(results, list) or not results or any(not isinstance(x, AccountAuthenticatedFinalResult) for x in results):
            raise ValueError("results must contain authenticated final-result evidence")
        sources = [x.provider_payload.source_id for x in results]
        if len(sources) != len(set(sources)):
            raise PermissionError("duplicate independent result source")
        consensus = reconcile_result_sources([x.match_record for x in results], self.policy)
        by_source = {x.provider_payload.source_id: x for x in results}
        if set(consensus.source_ids) != set(by_source):
            raise PermissionError("authenticated evidence source set does not match consensus")
        payload_digests = {source: by_source[source].provider_payload.payload_sha256 for source in consensus.source_ids}
        persisted_evidence_refs = []
        if self.raw_evidence_store is not None:
            for source in consensus.source_ids:
                verified = by_source[source].provider_payload
                matches = self.raw_evidence_store.find_by_source_digest(source, verified.payload_sha256)
                exact = [item for item in matches if item["raw_body"] == verified.raw_body]
                if len(exact) != 1:
                    raise PermissionError(
                        f"authenticated result must resolve to exactly one persisted raw evidence record: {source}"
                    )
                evidence = exact[0]
                if not evidence["chronology_accepted"] or evidence["quarantine_reason"] is not None:
                    raise PermissionError(f"persisted raw evidence is quarantined: {source}")
                persisted_evidence_refs.append({
                    "evidence_id": evidence["evidence_id"],
                    "source_id": source,
                    "body_sha256": evidence["body_sha256"],
                    "key_id": verified.key_id,
                    "signature_algorithm": verified.signature_algorithm,
                    "verified_payload_sha256": verified.payload_sha256,
                    "retrieved_at_utc": evidence["retrieved_at_utc"],
                })
        binding = self.ledger.get_fixture_binding_for_account(account_id, forecast_id)
        if not binding:
            raise PermissionError("forecast has no reviewed account-scoped fixture binding")
        record = consensus.match_record
        expected = (binding["canonical_match_id"], binding["competition"], binding["home_team"],
                    binding["away_team"], datetime.fromisoformat(binding["kickoff_utc"].replace("Z","+00:00")).astimezone(timezone.utc))
        actual = (record.match_id, record.competition, record.home_team, record.away_team, record.kickoff_utc.astimezone(timezone.utc))
        if expected != actual:
            raise PermissionError("result consensus does not match reviewed fixture binding")
        try:
            settled = datetime.fromisoformat(settled_at_utc.replace("Z","+00:00"))
        except (AttributeError, ValueError) as exc:
            raise ValueError("settled_at_utc must be an ISO-8601 timestamp") from exc
        if settled.tzinfo is None or settled.astimezone(timezone.utc) < max(x.provider_payload.received_at_utc for x in results):
            raise PermissionError("settlement timestamp must be timezone-aware and not precede evidence retrieval")
        forecasts = self.ledger.list_forecasts_page_for_account(account_id, "over_2_5", "champion", limit=100)
        forecast = next((x for x in forecasts["items"] if x["forecast_id"] == forecast_id), None)
        if not forecast:
            raise PermissionError("forecast is not in the requested account and strategy scope")
        outcome = int(record.over_2_5)
        provenance = {
            "verification": "authenticated_independent_consensus",
            "policy_version": self.policy.policy_version,
            "verified_source_ids": list(consensus.source_ids),
            "independence_group_ids": sorted({self.policy.source_independence_groups[s] for s in consensus.source_ids}),
            "evidence_payload_sha256": payload_digests,
            "source_authentication": {source: {
                "key_id": by_source[source].provider_payload.key_id,
                "algorithm": by_source[source].provider_payload.signature_algorithm,
                "key_registry_version": by_source[source].provider_payload.key_registry_version,
            } for source in consensus.source_ids},
            "persisted_raw_evidence": persisted_evidence_refs,
            "raw_evidence_traceability": "verified" if self.raw_evidence_store is not None else "not_configured",
            "consensus_fingerprint": consensus.consensus_fingerprint,
        }
        settlement_id = hashlib.sha256(f"{account_id}|{forecast_id}|{consensus.consensus_fingerprint}".encode()).hexdigest()
        self.ledger._record_verified_settlement(
            account_id=account_id, settlement_id=settlement_id, forecast_id=forecast_id,
            market_id="over_2_5", candidate_id="champion", canonical_match_id=record.match_id,
            home_goals=record.home_goals, away_goals=record.away_goals, outcome=outcome,
            source_provenance=provenance, settled_at_utc=settled_at_utc,
        )
        return {"status": "settlement_recorded", "settlement_id": settlement_id}

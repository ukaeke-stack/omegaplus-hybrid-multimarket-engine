"""Audit account settlements against authenticated independent final results."""
from __future__ import annotations
import json
from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
from omegaplus_engine.data.results_verification import ResultSourceTrustPolicy, reconcile_result_sources
from omegaplus_engine.strategy.account_final_result_evidence import AccountAuthenticatedFinalResult


class AccountSettlementAuditVerifier:
    def __init__(self, *, ledger, policy: ResultSourceTrustPolicy):
        if not isinstance(policy, ResultSourceTrustPolicy):
            raise ValueError("policy must be a ResultSourceTrustPolicy")
        if policy.source_independence_groups is None:
            raise ValueError("account settlement audit requires explicit source independence groups")
        self.ledger, self.policy = ledger, policy

    def verify_account_settlements(self, *, account_id: str, market_id: str, candidate_id: str,
                                   settlement_evidence,
                                   authenticated_results: Mapping[str, Sequence[AccountAuthenticatedFinalResult]] | None = None):
        if market_id != "over_2_5":
            raise PermissionError("audit verifier only supports over_2_5")
        rows = self.ledger.list_verified_settlements_for_account(account_id, market_id, candidate_id)
        evidence = list(settlement_evidence)
        ids = [x.get("settlement_id") for x in evidence if isinstance(x, dict)]
        if len(ids) != len(evidence) or len(ids) != len(set(ids)):
            raise PermissionError("duplicate or malformed report evidence")
        expected = {x["settlement_id"] for x in rows}
        if set(ids) != expected:
            raise PermissionError("report evidence must exactly match verified ledger settlements")
        if not rows:
            if authenticated_results not in (None, {}):
                raise PermissionError("authenticated results supplied for empty settlement scope")
            return {"status": "verified_audit_backed", "verified_settlements": []}
        if not isinstance(authenticated_results, Mapping) or set(authenticated_results) != expected:
            raise PermissionError("authenticated independent final-result records are required for every settlement")

        proofs = []
        for row in rows:
            provenance = json.loads(row["source_provenance"])
            claimed_sources = provenance.get("verified_source_ids", [])
            claimed_groups = provenance.get("independence_group_ids", [])
            if not isinstance(claimed_sources, list) or not claimed_sources:
                raise PermissionError("settlement source provenance is missing")
            if any(s not in self.policy.trusted_source_ids for s in claimed_sources):
                raise PermissionError("settlement contains a source that is not trusted")
            expected_groups = sorted({self.policy.source_independence_groups.get(s) for s in claimed_sources})
            if None in expected_groups or sorted(claimed_groups) != expected_groups:
                raise PermissionError("settlement independence provenance is invalid")
            report = next(x for x in evidence if x["settlement_id"] == row["settlement_id"])
            for key in ("forecast_id", "home_goals", "away_goals", "outcome"):
                if report.get(key) != row[key]:
                    raise PermissionError("report evidence does not match verified ledger settlement")
            binding = self.ledger.get_fixture_binding_for_account(account_id, row["forecast_id"])
            if not binding or binding["canonical_match_id"] != row["canonical_match_id"]:
                raise PermissionError("settlement fixture binding is missing or inconsistent")
            supplied = authenticated_results[row["settlement_id"]]
            if not isinstance(supplied, Sequence) or isinstance(supplied, (str, bytes)) or not supplied:
                raise PermissionError("authenticated independent final-result records are required")
            if any(not isinstance(x, AccountAuthenticatedFinalResult) for x in supplied):
                raise PermissionError("all source records must carry authenticated final-result envelopes")
            try:
                consensus = reconcile_result_sources([x.match_record for x in supplied], self.policy)
            except ValueError as exc:
                # Invalid evidence is an expected trust-boundary rejection.
                # Let unexpected TypeError/programming defects surface visibly.
                raise PermissionError(f"independent result reconciliation failed: {exc}") from exc
            record = consensus.match_record
            expected_kickoff = datetime.fromisoformat(binding["kickoff_utc"].replace("Z", "+00:00")).astimezone(timezone.utc)
            actual_fixture = (record.match_id, record.competition, record.home_team, record.away_team,
                              record.kickoff_utc.astimezone(timezone.utc))
            expected_fixture = (binding["canonical_match_id"], binding["competition"], binding["home_team"],
                                binding["away_team"], expected_kickoff)
            if actual_fixture != expected_fixture:
                raise PermissionError("authenticated results do not match reviewed fixture binding")
            if (record.home_goals, record.away_goals) != (row["home_goals"], row["away_goals"]):
                raise PermissionError("authenticated source scores do not match stored settlement")
            if row["outcome"] != int(record.home_goals + record.away_goals >= 3):
                raise PermissionError("settlement outcome does not match authenticated full-time score")
            actual_sources = sorted(consensus.source_ids)
            supplied_payload_hashes = sorted(item.provider_payload.sha256 for item in supplied)
            if supplied_payload_hashes != sorted(provenance.get("provider_payload_sha256", [])):
                raise PermissionError("authenticated provider payload hashes do not match stored settlement provenance")
            if provenance.get("consensus_fingerprint") != consensus.consensus_fingerprint:
                raise PermissionError("authenticated result consensus does not match stored settlement provenance")
            if provenance.get("policy_version") != self.policy.policy_version:
                raise PermissionError("settlement trust policy version does not match current audit policy")
            if actual_sources != sorted(claimed_sources):
                raise PermissionError("authenticated source identities do not match stored provenance")
            groups = sorted({self.policy.source_independence_groups[s] for s in actual_sources})
            if groups != sorted(claimed_groups) or len(groups) < self.policy.minimum_independent_sources:
                raise PermissionError("authenticated source independence groups do not meet policy")
            proofs.append({
                "settlement_id": row["settlement_id"], "forecast_id": row["forecast_id"],
                "canonical_match_id": row["canonical_match_id"], "account_id": account_id,
                "verification": "verified", "verified_source_ids": actual_sources,
                "independence_group_ids": groups, "consensus_fingerprint": consensus.consensus_fingerprint,
                "home_goals": row["home_goals"], "away_goals": row["away_goals"], "outcome": row["outcome"],
            })
        return {"status": "verified_audit_backed", "verified_settlements": proofs}

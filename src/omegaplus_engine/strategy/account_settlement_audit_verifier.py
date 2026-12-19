"""Strict report-to-ledger audit verification for account-scoped settlements."""
from __future__ import annotations
import json
from omegaplus_engine.data.results_verification import ResultSourceTrustPolicy

class AccountSettlementAuditVerifier:
    def __init__(self, *, ledger, policy: ResultSourceTrustPolicy):
        if not isinstance(policy, ResultSourceTrustPolicy):
            raise ValueError("policy must be a ResultSourceTrustPolicy")
        if policy.source_independence_groups is None:
            raise ValueError("account settlement audit requires explicit source independence groups")
        self.ledger, self.policy = ledger, policy

    def verify_account_settlements(self, *, account_id: str, market_id: str, candidate_id: str, settlement_evidence):
        if not isinstance(account_id, str) or not account_id.strip():
            raise ValueError("account_id must be non-empty")
        if not isinstance(candidate_id, str) or not candidate_id.strip():
            raise ValueError("candidate_id must be non-empty")
        if market_id != "over_2_5":
            raise PermissionError("audit verifier only supports over_2_5")
        rows = self.ledger.list_verified_settlements_for_account(account_id, market_id, candidate_id)
        if not isinstance(settlement_evidence, (list, tuple)):
            raise ValueError("settlement_evidence must be a list or tuple")
        evidence = list(settlement_evidence)
        ids = []
        for item in evidence:
            if not isinstance(item, dict):
                raise PermissionError("malformed report evidence")
            settlement_id = item.get("settlement_id")
            if not isinstance(settlement_id, str) or not settlement_id.strip():
                raise PermissionError("report evidence settlement IDs must be non-empty strings")
            ids.append(settlement_id)
        if len(ids) != len(set(ids)):
            raise PermissionError("duplicate report evidence settlement IDs")
        expected = {row["settlement_id"] for row in rows}
        if set(ids) != expected:
            raise PermissionError("report evidence must exactly match verified ledger settlements")
        proofs = []
        for row in rows:
            try:
                provenance = json.loads(row["source_provenance"])
            except (TypeError, ValueError) as exc:
                raise PermissionError("settlement source provenance is malformed") from exc
            if not isinstance(provenance, dict):
                raise PermissionError("settlement source provenance must be an object")
            sources = provenance.get("verified_source_ids")
            groups = provenance.get("independence_group_ids")
            if (
                not isinstance(sources, list) or not sources
                or any(not isinstance(source, str) or not source.strip() for source in sources)
                or len(sources) != len(set(sources))
            ):
                raise PermissionError("settlement source provenance contains invalid or duplicate source IDs")
            if (
                not isinstance(groups, list) or not groups
                or any(not isinstance(group, str) or not group.strip() for group in groups)
                or len(groups) != len(set(groups))
            ):
                raise PermissionError("settlement independence provenance contains invalid or duplicate groups")
            if any(source not in self.policy.trusted_source_ids for source in sources):
                raise PermissionError("settlement contains a source that is not trusted")
            expected_groups = {self.policy.source_independence_groups.get(source) for source in sources}
            if None in expected_groups or set(groups) != expected_groups:
                raise PermissionError("settlement independence provenance does not match configured source groups")
            if len(expected_groups) < self.policy.minimum_independent_sources:
                raise PermissionError("settlement does not meet the minimum independent source count")
            report = next(item for item in evidence if item["settlement_id"] == row["settlement_id"])
            expected_outcome = int(row["home_goals"] + row["away_goals"] >= 3)
            if row["outcome"] != expected_outcome:
                raise PermissionError("ledger settlement outcome does not match Over 2.5 score")
            for key in ("forecast_id", "home_goals", "away_goals", "outcome"):
                if type(report.get(key)) is not type(row[key]) or report.get(key) != row[key]:
                    raise PermissionError("report evidence does not match verified ledger settlement")
            binding = self.ledger.get_fixture_binding_for_account(account_id, row["forecast_id"])
            if not binding or binding["canonical_match_id"] != row["canonical_match_id"]:
                raise PermissionError("settlement fixture binding is missing or inconsistent")
            proofs.append({
                "settlement_id": row["settlement_id"], "forecast_id": row["forecast_id"],
                "canonical_match_id": row["canonical_match_id"],
                "account_id": account_id, "verification": "verified",
                "verified_source_ids": sorted(sources), "independence_group_ids": sorted(groups),
                "home_goals": row["home_goals"], "away_goals": row["away_goals"],
                "outcome": row["outcome"],
            })
        return {"status": "verified_audit_backed", "verified_settlements": proofs}

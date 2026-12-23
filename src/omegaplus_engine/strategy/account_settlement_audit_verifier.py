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

    def verify_account_settlements(self, *, account_id: str, sport_id: str, market_id: str, candidate_id: str, settlement_evidence):
        if market_id != "over_2_5":
            raise PermissionError("audit verifier only supports over_2_5")
        if not isinstance(sport_id, str) or not sport_id.strip():
            raise PermissionError("audit verification requires an explicit sport_id")
        rows = self.ledger.list_verified_settlements_for_account(
            account_id, market_id, candidate_id, sport_id=sport_id
        )
        if any(row.get("sport_id") != sport_id for row in rows):
            raise PermissionError("settlement sport scope is missing or inconsistent")
        evidence = list(settlement_evidence)
        ids = [x.get("settlement_id") for x in evidence if isinstance(x, dict)]
        if len(ids) != len(evidence) or len(ids) != len(set(ids)):
            raise PermissionError("duplicate or malformed report evidence")
        expected = {x["settlement_id"] for x in rows}
        supplied = set(ids)
        if supplied != expected:
            raise PermissionError("report evidence must exactly match verified ledger settlements")
        proofs = []
        for row in rows:
            provenance = json.loads(row["source_provenance"])
            sources = provenance.get("verified_source_ids", [])
            groups = provenance.get("independence_group_ids", [])
            if not sources or any(s not in self.policy.trusted_source_ids for s in sources):
                raise PermissionError("settlement contains a source that is not trusted")
            expected_groups = sorted({self.policy.source_independence_groups.get(s) for s in sources})
            if None in expected_groups or sorted(groups) != expected_groups or len(set(groups)) < self.policy.minimum_independent_sources:
                raise PermissionError("settlement independence provenance is invalid")
            report = next(x for x in evidence if x["settlement_id"] == row["settlement_id"])
            expected_outcome = int(row["home_goals"] + row["away_goals"] >= 3)
            if row["outcome"] != expected_outcome:
                raise PermissionError("ledger settlement outcome does not match Over 2.5 score")
            for key in ("forecast_id", "home_goals", "away_goals", "outcome"):
                if report.get(key) != row[key]:
                    raise PermissionError("report evidence does not match verified ledger settlement")
            binding = self.ledger.get_fixture_binding_for_account(
                account_id, row["forecast_id"], sport_id=sport_id
            )
            if (not binding or binding.get("sport_id") != sport_id
                    or binding["canonical_match_id"] != row["canonical_match_id"]):
                raise PermissionError("settlement fixture binding is missing or inconsistent")
            proofs.append({
                "settlement_id":row["settlement_id"], "forecast_id":row["forecast_id"],
                "account_id":account_id, "verification":"verified",
                "verified_source_ids":sorted(sources), "independence_group_ids":sorted(groups),
                "home_goals":row["home_goals"], "away_goals":row["away_goals"],
                "outcome":row["outcome"],
            })
        return {"status":"verified_audit_backed","verified_settlements":proofs}

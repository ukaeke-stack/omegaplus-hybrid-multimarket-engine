"""Strict report-to-ledger audit verification for account-scoped settlements."""
from __future__ import annotations
import json
from datetime import datetime
from omegaplus_engine.data.result_evidence import HMACResultEvidenceVerifier
from omegaplus_engine.data.results_verification import ResultSourceTrustPolicy

class AccountSettlementAuditVerifier:
    def __init__(self, *, ledger, policy: ResultSourceTrustPolicy, result_verifier: HMACResultEvidenceVerifier):
        if not isinstance(policy, ResultSourceTrustPolicy):
            raise ValueError("policy must be a ResultSourceTrustPolicy")
        if policy.source_independence_groups is None:
            raise ValueError("account settlement audit requires explicit source independence groups")
        if not isinstance(result_verifier, HMACResultEvidenceVerifier):
            raise ValueError("result_verifier must be a configured HMACResultEvidenceVerifier")
        self.ledger, self.policy, self.result_verifier = ledger, policy, result_verifier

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
            durable_rows = self.ledger.list_settlement_provider_evidence(account_id, row["settlement_id"])
            if not durable_rows:
                raise PermissionError("settlement has no durable authenticated provider evidence")
            verified_payloads = []
            normalized_sources = []
            for stored in durable_rows:
                try:
                    raw_body = bytes(stored["raw_body"])
                    if __import__("hashlib").sha256(raw_body).hexdigest() != stored["raw_body_sha256"]:
                        raise PermissionError("persisted provider payload digest mismatch")
                    verified = self.result_verifier.verify_persisted_evidence(
                        source_id=stored["source_id"], key_id=stored["key_id"],
                        timestamp=stored["signed_timestamp"], signature_hex=stored["signature_hex"],
                        raw_body=raw_body,
                        verified_at_utc=datetime.fromisoformat(stored["verified_at_utc"].replace("Z", "+00:00")),
                    )
                    payload = json.loads(raw_body.decode("utf-8"))
                    fixture = payload.get("fixture") if isinstance(payload, dict) else None
                    status = payload.get("status") if isinstance(payload, dict) else None
                    score = payload.get("score") if isinstance(payload, dict) else None
                    if fixture != row["canonical_match_id"] or status != "FT":
                        raise PermissionError("persisted provider payload fixture or status mismatch")
                    if not isinstance(score, (list, tuple)) or len(score) != 2:
                        raise PermissionError("persisted provider payload score is malformed")
                    if type(score[0]) is not int or type(score[1]) is not int:
                        raise PermissionError("persisted provider payload score is malformed")
                    if (score[0], score[1]) != (row["home_goals"], row["away_goals"]):
                        raise PermissionError("persisted provider payload score conflicts with settlement")
                    normalized_sources.append(verified.source_id)
                    verified_payloads.append(verified)
                except (UnicodeDecodeError, TypeError, ValueError, KeyError) as exc:
                    raise PermissionError("persisted provider evidence is malformed or unverifiable") from exc
            if len(normalized_sources) != len(set(normalized_sources)):
                raise PermissionError("durable provider evidence contains duplicate sources")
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
            if sorted(normalized_sources) != sorted(sources):
                raise PermissionError("durable authenticated sources do not match settlement provenance")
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

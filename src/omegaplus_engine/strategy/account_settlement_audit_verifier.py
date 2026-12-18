"""Re-verify report settlement rows against immutable account ledger evidence."""
from __future__ import annotations

import json

from omegaplus_engine.data.results_verification import ResultSourceTrustPolicy


class AccountSettlementAuditVerifier:
    def __init__(self, *, ledger, policy: ResultSourceTrustPolicy, raw_evidence_store=None):
        if not isinstance(policy, ResultSourceTrustPolicy):
            raise ValueError("policy must be a ResultSourceTrustPolicy")
        self.ledger = ledger
        self.policy = policy
        self.raw_evidence_store = raw_evidence_store

    def verify_account_settlements(self, *, account_id: str, market_id: str, candidate_id: str,
                                   settlement_evidence: list[dict]) -> dict:
        if market_id != "over_2_5":
            raise PermissionError("audit verifier only supports the over_2_5 market")
        if not isinstance(settlement_evidence, list):
            raise ValueError("settlement_evidence must be a list")
        ids = [row.get("settlement_id") for row in settlement_evidence if isinstance(row, dict)]
        if len(ids) != len(set(ids)):
            raise PermissionError("duplicate report evidence")
        rows = self.ledger.list_verified_settlements_for_account(account_id, market_id, candidate_id)
        expected = {row["settlement_id"]: row for row in rows}
        supplied = {row.get("settlement_id"): row for row in settlement_evidence if isinstance(row, dict)}
        if len(supplied) != len(settlement_evidence) or set(supplied) != set(expected):
            raise PermissionError("report evidence must exactly match account ledger settlements")
        proofs = []
        for settlement_id, row in expected.items():
            report = supplied[settlement_id]
            for key in ("forecast_id", "home_goals", "away_goals", "outcome"):
                if report.get(key) != row[key]:
                    raise PermissionError("report evidence differs from immutable ledger")
            try:
                provenance = json.loads(row["source_provenance"])
            except (TypeError, json.JSONDecodeError) as exc:
                raise PermissionError("settlement provenance is invalid") from exc
            sources = provenance.get("verified_source_ids")
            groups = provenance.get("independence_group_ids")
            if not isinstance(sources, list) or len(sources) < self.policy.minimum_independent_sources:
                raise PermissionError("settlement provenance has insufficient trusted sources")
            if any(source not in self.policy.trusted_source_ids for source in sources):
                raise PermissionError("settlement provenance contains a source that is not trusted")
            expected_groups = {self.policy.source_independence_groups[source] for source in sources}
            if len(expected_groups) < self.policy.minimum_independent_sources or sorted(expected_groups) != groups:
                raise PermissionError("settlement provenance does not demonstrate independent sources")
            auth = provenance.get("source_authentication")
            if not isinstance(auth, dict) or set(auth) != set(sources):
                raise PermissionError("settlement authentication provenance does not cover the trusted source set")
            for source, metadata in auth.items():
                if (not isinstance(metadata, dict) or not isinstance(metadata.get("key_id"), str)
                    or not metadata["key_id"].strip() or metadata.get("algorithm") != "hmac-sha256"):
                    raise PermissionError("settlement authentication metadata is malformed")
                registry_version = metadata.get("key_registry_version")
                if registry_version is not None and (not isinstance(registry_version, str) or not registry_version.strip()):
                    raise PermissionError("settlement key registry version is malformed")
            evidence_refs = provenance.get("persisted_raw_evidence")
            if self.raw_evidence_store is not None:
                if provenance.get("raw_evidence_traceability") != "verified" or not isinstance(evidence_refs, list):
                    raise PermissionError("settlement lacks persisted raw evidence traceability")
                if {item.get("source_id") for item in evidence_refs if isinstance(item, dict)} != set(sources) or len(evidence_refs) != len(sources):
                    raise PermissionError("persisted evidence references do not cover the trusted source set")
                for evidence_ref in evidence_refs:
                    if not isinstance(evidence_ref, dict):
                        raise PermissionError("persisted evidence reference is malformed")
                    stored = self.raw_evidence_store.get(evidence_ref.get("evidence_id", ""))
                    if stored is None:
                        raise PermissionError("referenced raw evidence record is missing")
                    if (
                        stored["source_id"] != evidence_ref.get("source_id")
                        or stored["body_sha256"] != evidence_ref.get("body_sha256")
                        or stored["body_sha256"] != evidence_ref.get("verified_payload_sha256")
                        or stored["chronology_accepted"] != 1
                        or stored["quarantine_reason"] is not None
                    ):
                        raise PermissionError("referenced raw evidence failed integrity or chronology checks")
            binding = self.ledger.get_fixture_binding_for_account(account_id, row["forecast_id"])
            if not binding or binding["canonical_match_id"] != row["canonical_match_id"]:
                raise PermissionError("settlement is not bound to this account's reviewed fixture")
            if row["outcome"] != int(row["home_goals"] + row["away_goals"] >= 3):
                raise PermissionError("settlement outcome does not match Over 2.5 score")
            proofs.append({
                "account_id": account_id, "settlement_id": settlement_id,
                "forecast_id": row["forecast_id"], "verification": "verified",
                "verified_source_ids": sorted(sources), "independence_group_ids": sorted(expected_groups),
                "raw_evidence_ids": sorted(item["evidence_id"] for item in evidence_refs) if self.raw_evidence_store is not None else [],
                "raw_evidence_traceability": "verified" if self.raw_evidence_store is not None else "not_checked",
                "home_goals": row["home_goals"], "away_goals": row["away_goals"], "outcome": row["outcome"],
            })
        return {"status": "verified_audit_backed", "verified_settlements": proofs}

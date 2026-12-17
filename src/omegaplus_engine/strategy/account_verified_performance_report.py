"""Account-scoped verification adapter for Prediction Centre performance reports.

The verifier is an explicit trust-boundary dependency. The account publication
ledger's source_provenance string alone is not proof of authenticated results.
"""
from __future__ import annotations

from typing import Any, Protocol
import hashlib
import json


class AccountSettlementVerifier(Protocol):
    def verify_account_settlements(
        self, *, account_id: str, market_id: str, candidate_id: str,
        settlement_evidence: list[dict[str, Any]],
    ) -> dict[str, Any]: ...


class AccountVerifiedPerformanceReportService:
    """Compose account metrics with an independently scoped audit verifier.

    The injected verifier must authenticate provider evidence and final status,
    and return one audit-backed verification row per supplied settlement.
    """

    def __init__(self, report_service: object, verifier: AccountSettlementVerifier) -> None:
        if not callable(getattr(report_service, "build", None)):
            raise ValueError("report_service must expose build")
        if not callable(getattr(verifier, "verify_account_settlements", None)):
            raise ValueError("verifier must expose verify_account_settlements")
        self.report_service = report_service
        self.verifier = verifier

    def build_for_account(
        self, account_id: str, market_id: str, candidate_id: str, **kwargs: Any,
    ) -> dict[str, Any]:
        for name, value in (("account_id", account_id), ("market_id", market_id),
                            ("candidate_id", candidate_id)):
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{name} must be non-empty")
        account, market, candidate = account_id.strip(), market_id.strip(), candidate_id.strip()
        report = self.report_service.build(account, market, candidate, **kwargs)
        if not isinstance(report, dict):
            raise RuntimeError("account performance report builder returned an invalid report")
        if (report.get("account_id"), report.get("market_id"), report.get("candidate_id")) != (
            account, market, candidate
        ):
            raise PermissionError("account performance report identity does not match request")
        evidence = report.get("settlement_evidence")
        if not isinstance(evidence, list) or any(not isinstance(row, dict) for row in evidence):
            raise RuntimeError("account performance report has malformed settlement evidence")

        verification = self.verifier.verify_account_settlements(
            account_id=account,
            market_id=market,
            candidate_id=candidate,
            settlement_evidence=evidence,
        )
        if not isinstance(verification, dict) or verification.get("status") != "verified_audit_backed":
            raise PermissionError("account settlements are not backed by the trusted verification audit")
        audit_fingerprint = verification.get("audit_fingerprint")
        if not isinstance(audit_fingerprint, str) or not audit_fingerprint.startswith("sha256:"):
            raise PermissionError("trusted verifier did not provide a batch audit fingerprint")
        verified_rows = verification.get("verified_settlements")
        if not isinstance(verified_rows, list) or any(not isinstance(row, dict) for row in verified_rows):
            raise RuntimeError("trusted verifier returned malformed settlement evidence")

        evidence_pairs = [
            (row.get("settlement_id"), row.get("forecast_id")) for row in evidence
        ]
        expected = set(evidence_pairs)
        if len(expected) != len(evidence) or len({pair[0] for pair in evidence_pairs}) != len(evidence):
            raise ValueError("account report contains duplicate settlement identities")
        if any(not all(isinstance(value, str) and value for value in pair) for pair in expected):
            raise ValueError("account settlement evidence is missing stable identifiers")
        actual_pairs = [
            (row.get("settlement_id"), row.get("forecast_id")) for row in verified_rows
        ]
        if len(actual_pairs) != len(set(actual_pairs)) or set(actual_pairs) != expected:
            raise PermissionError("trusted audit evidence does not exactly cover the requested account settlements")

        verified_by_pair = {
            (row["settlement_id"], row["forecast_id"]): row for row in verified_rows
        }
        enriched = []
        for row in evidence:
            proof = verified_by_pair[(row["settlement_id"], row["forecast_id"])]
            if (
                proof.get("account_id") != account
                or proof.get("market_id") != market
                or proof.get("candidate_id") != candidate
            ):
                raise PermissionError("trusted audit proof scope does not match the requested account")
            if (
                proof.get("outcome") != row.get("outcome")
                or proof.get("home_goals") != row.get("home_goals")
                or proof.get("away_goals") != row.get("away_goals")
            ):
                raise PermissionError("trusted audit score or outcome does not match account settlement")
            if proof.get("verification") != "verified" or not isinstance(
                proof.get("audit_event_fingerprint"), str
            ) or not proof["audit_event_fingerprint"].startswith("sha256:"):
                raise PermissionError("trusted verifier returned an incomplete audit proof")
            source_ids = proof.get("verified_source_ids")
            group_ids = proof.get("independence_group_ids")
            if (
                not isinstance(source_ids, list) or not source_ids
                or any(not isinstance(source, str) or not source for source in source_ids)
                or len(set(source_ids)) != len(source_ids)
                or not isinstance(group_ids, list) or len(group_ids) != len(source_ids)
                or any(not isinstance(group, str) or not group for group in group_ids)
                or len(set(group_ids)) != len(group_ids)
            ):
                raise PermissionError("trusted verifier did not establish independent source provenance")
            enriched.append({
                **row,
                "verification": "verified_audit_match",
                "audit_event_fingerprint": proof["audit_event_fingerprint"],
                "verified_source_ids": sorted(source_ids),
                "independence_group_ids": sorted(group_ids),
                "policy_version": proof.get("policy_version"),
                "consensus_fingerprint": proof.get("consensus_fingerprint"),
            })

        result = dict(report)
        result["settlement_evidence"] = enriched
        result["settlement_verification"] = "verified_audit_backed"
        result["verification_audit_fingerprint"] = audit_fingerprint
        result.pop("report_fingerprint", None)
        result.pop("report_id", None)
        canonical = json.dumps(result, sort_keys=True, separators=(",", ":"), allow_nan=False)
        result["report_fingerprint"] = "sha256:" + hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        result["report_id"] = result["report_fingerprint"]
        return result

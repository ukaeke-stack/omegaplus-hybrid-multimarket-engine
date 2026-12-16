"""Fail-closed publication of performance reports backed by verified audit events."""
from __future__ import annotations

import hashlib
import json
from typing import Any

from omegaplus_engine.data.verified_result_settlement import VerifiedSettlementAuditStore


def _decode_event(row: dict[str, Any]) -> dict[str, Any]:
    raw = row.get("payload_json")
    if not isinstance(raw, str):
        raise ValueError("verified settlement audit payload is missing")
    expected = "sha256:" + hashlib.sha256(raw.encode("utf-8")).hexdigest()
    if row.get("event_fingerprint") != expected:
        raise ValueError("verified settlement audit event fingerprint mismatch")
    payload = json.loads(raw)
    if not isinstance(payload, dict):
        raise ValueError("verified settlement audit payload must be an object")
    return payload


class VerifiedPerformanceReportService:
    """Only expose settled performance rows backed by the guarded settlement audit.

    This composes with the domain report builder; it is not an authentication,
    tenant-authorization, or tamper-proof storage boundary.
    """

    def __init__(self, report_service: object, audit_store: VerifiedSettlementAuditStore) -> None:
        if not callable(getattr(report_service, "build", None)):
            raise ValueError("report_service must expose build")
        if not isinstance(audit_store, VerifiedSettlementAuditStore):
            raise ValueError("audit_store must be a VerifiedSettlementAuditStore")
        if not callable(getattr(audit_store, "list_settlement_records", None)):
            raise ValueError("audit_store must expose verified settlement records")
        self.report_service = report_service
        self.audit_store = audit_store

    def build(self, market_id: str, candidate_id: str, **kwargs: Any) -> dict[str, Any]:
        report = self.report_service.build(market_id, candidate_id, **kwargs)
        evidence = report.get("settlement_evidence")
        if not isinstance(evidence, list):
            raise ValueError("performance report settlement_evidence must be a list")

        verified_by_fingerprint: dict[str, list[dict[str, Any]]] = {}
        for row in self.audit_store.list_settlement_records():
            payload = _decode_event(row)
            if payload.get("settlement_status") != "settlement_recorded":
                continue
            fingerprint = payload.get("settlement_fingerprint")
            if isinstance(fingerprint, str) and fingerprint:
                verified_by_fingerprint.setdefault(fingerprint, []).append((row, payload))

        enriched = []
        seen_fingerprints: set[str] = set()
        for item in evidence:
            if not isinstance(item, dict):
                raise ValueError("settlement evidence rows must be objects")
            fingerprint = item.get("settlement_fingerprint")
            matches = verified_by_fingerprint.get(fingerprint, [])
            if len(matches) != 1:
                raise ValueError("settlement is missing a unique verified audit record")
            audit_row, payload = matches[0]
            if fingerprint in seen_fingerprints:
                raise ValueError("duplicate settlement fingerprint in performance report")
            seen_fingerprints.add(fingerprint)

            paired_events = self.audit_store.list_events(audit_row["event_key"])
            authorized = [row for row in paired_events if row.get("event_type") == "settlement_authorized"]
            if len(authorized) != 1:
                raise ValueError("verified settlement is missing its unique authorization audit event")
            authorized_payload = _decode_event(authorized[0])
            if payload.get("market_id") != market_id or payload.get("candidate_id") != candidate_id:
                raise ValueError("verified audit cohort does not match requested performance report")
            if (
                authorized_payload.get("consensus_fingerprint") != payload.get("consensus_fingerprint")
                or authorized_payload.get("fixture") != payload.get("fixture")
                or authorized_payload.get("evidence") != payload.get("evidence")
            ):
                raise ValueError("settlement authorization and recording audit events do not match")

            fixture = payload.get("fixture")
            if not isinstance(fixture, dict):
                raise ValueError("verified audit record has no fixture identity")
            if (
                fixture.get("match_id") != item.get("match_id")
                or fixture.get("home_goals") is None
                or fixture.get("away_goals") is None
            ):
                raise ValueError("verified audit fixture does not match report settlement")
            expected_outcome = int(fixture["home_goals"]) + int(fixture["away_goals"]) > 2
            if item.get("outcome") not in (0, 1) or int(item["outcome"]) != int(expected_outcome):
                raise ValueError("verified audit outcome does not match report settlement")
            enriched.append({
                **item,
                "verification": "verified_audit_match",
                "audit_event_key": audit_row["event_key"],
                "audit_event_fingerprint": audit_row["event_fingerprint"],
                "consensus_fingerprint": payload.get("consensus_fingerprint"),
                "policy_version": payload.get("policy_version"),
                "verified_source_ids": payload.get("source_ids", []),
                "independence_group_ids": payload.get("independence_group_ids", []),
                "evidence": payload.get("evidence", []),
            })

        result = dict(report)
        result["settlement_evidence"] = enriched
        result["settlement_verification"] = "verified_audit_backed"
        result.pop("report_fingerprint", None)
        result.pop("report_id", None)
        canonical = json.dumps(result, sort_keys=True, separators=(",", ":"), allow_nan=False)
        result["report_fingerprint"] = "sha256:" + hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        result["report_id"] = result["report_fingerprint"]
        return result

"""Authenticated-context, read-only reporting facade for prospective shadow forecasts.

This module is framework-neutral. Authentication must be performed by the hosting
application; callers pass a principal created by trusted middleware, never by
parsing caller-controlled identity headers in this module.
"""
from __future__ import annotations

import base64
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import hmac
import json
import math
from typing import Mapping

from omegaplus_engine.strategy.performance_drift import ShadowPerformanceDriftAnalyzer


@dataclass(frozen=True)
class ReportingPrincipal:
    """Resource-level reporting grants supplied by trusted authentication middleware."""

    subject: str
    allowed_market_ids: frozenset[str]
    allowed_candidate_ids: frozenset[str]

    def __post_init__(self) -> None:
        if not isinstance(self.subject, str) or not self.subject.strip():
            raise ValueError("principal subject must be non-empty")
        for name, values in (
            ("allowed_market_ids", self.allowed_market_ids),
            ("allowed_candidate_ids", self.allowed_candidate_ids),
        ):
            if not isinstance(values, frozenset) or not values:
                raise ValueError(f"{name} must be a non-empty frozenset")
            if any(not isinstance(value, str) or not value.strip() or value == "*"
                   for value in values):
                raise ValueError(f"{name} must contain explicit non-wildcard identifiers")


def _aware_utc(value: datetime, name: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name} must be timezone-aware")
    return value.astimezone(timezone.utc)


class _VerifiedOnlyLedger:
    """Restrict analyzer inputs to settlements with a completed guarded audit event."""

    def __init__(self, ledger: object, audit_store: object) -> None:
        self._ledger = ledger
        self._audit_store = audit_store

    def list_forecasts(self, market_id: str, candidate_id: str) -> list[dict]:
        return self._ledger.list_forecasts(market_id, candidate_id)

    def list_settlements(self, market_id: str, candidate_id: str) -> list[dict]:
        rows = self._ledger.list_settlements(market_id, candidate_id)
        events = self._audit_store.list_events_for_scope(market_id, candidate_id)
        authorized = {
            event["payload"].get("fixture", {}).get("match_id"):
            event["payload"].get("settlement_fingerprint")
            for event in events if event["event_type"] == "settlement_recorded"
        }
        return [
            row for row in rows
            if authorized.get(row["match_id"]) == row["settlement_fingerprint"]
        ]


class ShadowReportingService:
    """Read-only, fail-closed reporting over the verified shadow settlement ledger.

    This is not yet a publication-history API: ShadowForecastLedger records
    prospective shadow forecasts, not APP-20/APP-21 published application
    forecasts. It exposes only data that exists in that ledger.
    """

    def __init__(
        self,
        *,
        ledger: object,
        audit_store: object,
        cursor_secret: bytes,
        maximum_page_size: int = 100,
    ) -> None:
        if not callable(getattr(ledger, "list_forecasts", None)) or not callable(
            getattr(ledger, "list_settlements", None)
        ):
            raise ValueError("ledger must expose read-only forecast and settlement listing")
        if not callable(getattr(audit_store, "list_events_for_scope", None)):
            raise ValueError("audit_store must expose list_events_for_scope")
        if not isinstance(cursor_secret, bytes) or len(cursor_secret) < 32:
            raise ValueError("cursor_secret must contain at least 32 bytes")
        if (isinstance(maximum_page_size, bool) or not isinstance(maximum_page_size, int)
                or not 1 <= maximum_page_size <= 500):
            raise ValueError("maximum_page_size must be between 1 and 500")
        self._ledger = ledger
        self._audit_store = audit_store
        self._cursor_secret = cursor_secret
        self._maximum_page_size = maximum_page_size
        self._verified_ledger = _VerifiedOnlyLedger(ledger, audit_store)

    @staticmethod
    def _authorize(principal: ReportingPrincipal, market_id: str, candidate_id: str) -> None:
        if not isinstance(principal, ReportingPrincipal):
            raise PermissionError("an authenticated ReportingPrincipal is required")
        if market_id not in principal.allowed_market_ids:
            raise PermissionError("principal is not authorized for this market")
        if candidate_id not in principal.allowed_candidate_ids:
            raise PermissionError("principal is not authorized for this candidate")

    def _encode_cursor(self, market_id: str, candidate_id: str, kickoff: str, match_id: str) -> str:
        payload = json.dumps(
            {"v": 1, "market": market_id, "candidate": candidate_id,
             "kickoff": kickoff, "match": match_id},
            sort_keys=True, separators=(",", ":"),
        ).encode("utf-8")
        signature = hmac.new(self._cursor_secret, payload, hashlib.sha256).digest()
        return base64.urlsafe_b64encode(payload + signature).decode("ascii").rstrip("=")

    def _decode_cursor(self, cursor: str, market_id: str, candidate_id: str) -> tuple[str, str]:
        if not isinstance(cursor, str) or not cursor or len(cursor) > 2048:
            raise ValueError("cursor is invalid")
        try:
            raw = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4))
            payload, signature = raw[:-32], raw[-32:]
            expected = hmac.new(self._cursor_secret, payload, hashlib.sha256).digest()
            if len(signature) != 32 or not hmac.compare_digest(signature, expected):
                raise ValueError("cursor signature is invalid")
            decoded = json.loads(payload)
        except (ValueError, UnicodeError, json.JSONDecodeError) as exc:
            raise ValueError("cursor is invalid") from exc
        if (not isinstance(decoded, dict) or decoded.get("v") != 1
                or decoded.get("market") != market_id
                or decoded.get("candidate") != candidate_id
                or not isinstance(decoded.get("kickoff"), str)
                or not isinstance(decoded.get("match"), str)):
            raise ValueError("cursor does not match this reporting query")
        return decoded["kickoff"], decoded["match"]

    def list_forecasts(
        self,
        principal: ReportingPrincipal,
        market_id: str,
        candidate_id: str,
        *,
        limit: int = 50,
        cursor: str | None = None,
    ) -> dict:
        self._authorize(principal, market_id, candidate_id)
        if (isinstance(limit, bool) or not isinstance(limit, int)
                or not 1 <= limit <= self._maximum_page_size):
            raise ValueError(f"limit must be between 1 and {self._maximum_page_size}")
        rows = self._ledger.list_forecasts(market_id, candidate_id)
        rows.sort(key=lambda row: (row["kickoff_utc"], row["match_id"]))
        if cursor is not None:
            last_kickoff, last_match = self._decode_cursor(cursor, market_id, candidate_id)
            rows = [
                row for row in rows
                if (row["kickoff_utc"], row["match_id"]) > (last_kickoff, last_match)
            ]
        page = rows[:limit]
        next_cursor = None
        if len(rows) > limit and page:
            last = page[-1]
            next_cursor = self._encode_cursor(
                market_id, candidate_id, last["kickoff_utc"], last["match_id"]
            )
        return {
            "items": page,
            "next_cursor": next_cursor,
            "returned": len(page),
            "read_only": True,
            "record_type": "prospective_shadow_forecast",
        }

    def get_forecast(
        self, principal: ReportingPrincipal, market_id: str,
        candidate_id: str, match_id: str,
    ) -> dict:
        self._authorize(principal, market_id, candidate_id)
        if not isinstance(match_id, str) or not match_id.strip():
            raise ValueError("match_id must be non-empty")
        matches = [
            row for row in self._ledger.list_forecasts(market_id, candidate_id)
            if row["match_id"] == match_id
        ]
        if not matches:
            raise LookupError("forecast not found")
        return {"item": matches[0], "record_type": "prospective_shadow_forecast",
                "read_only": True}

    def get_settlement(
        self, principal: ReportingPrincipal, market_id: str,
        candidate_id: str, match_id: str,
    ) -> dict:
        self._authorize(principal, market_id, candidate_id)
        forecast = self.get_forecast(principal, market_id, candidate_id, match_id)["item"]
        rows = [
            row for row in self._ledger.list_settlements(market_id, candidate_id)
            if row["match_id"] == match_id
        ]
        if not rows:
            return {"match_id": match_id, "status": "pending", "score": None,
                    "settlement_fingerprint": None, "read_only": True}
        settlement = rows[0]
        events = self._audit_store.list_events_for_scope(market_id, candidate_id)
        verified = [
            event for event in events
            if event["event_type"] == "settlement_recorded"
            and event["payload"].get("fixture", {}).get("match_id") == match_id
            and event["payload"].get("settlement_fingerprint")
                == settlement["settlement_fingerprint"]
        ]
        if not verified:
            return {"match_id": match_id, "status": "unverified", "score": None,
                    "settlement_fingerprint": None, "read_only": True}
        provenance = verified[-1]["payload"]
        fixture = provenance["fixture"]
        return {
            "match_id": match_id,
            "status": "settled",
            "score": {"home": fixture["home_goals"], "away": fixture["away_goals"]},
            "outcome": settlement["outcome"],
            "settled_at_utc": settlement["settled_at_utc"],
            "settlement_fingerprint": settlement["settlement_fingerprint"],
            "consensus_fingerprint": provenance.get("consensus_fingerprint"),
            "policy_version": provenance.get("policy_version"),
            "source_ids": provenance.get("source_ids", []),
            "independence_group_ids": provenance.get("independence_group_ids", []),
            "evidence": provenance.get("evidence", []),
            "read_only": True,
        }

    def build_performance_report(
        self,
        principal: ReportingPrincipal,
        market_id: str,
        candidate_id: str,
        *,
        baseline_start_utc: datetime,
        baseline_end_utc: datetime,
        recent_start_utc: datetime,
        recent_end_utc: datetime,
        minimum_samples: int = 30,
        bootstrap_replicates: int = 2000,
    ) -> dict:
        self._authorize(principal, market_id, candidate_id)
        baseline_start = _aware_utc(baseline_start_utc, "baseline_start_utc")
        baseline_end = _aware_utc(baseline_end_utc, "baseline_end_utc")
        recent_start = _aware_utc(recent_start_utc, "recent_start_utc")
        recent_end = _aware_utc(recent_end_utc, "recent_end_utc")
        if baseline_end <= baseline_start or recent_end <= recent_start:
            raise ValueError("report windows must have positive duration")
        if recent_start < baseline_end:
            raise ValueError("baseline and recent windows must be chronological and non-overlapping")
        if (isinstance(minimum_samples, bool) or not isinstance(minimum_samples, int)
                or minimum_samples < 2):
            raise ValueError("minimum_samples must be an integer of at least 2")
        forecasts = self._ledger.list_forecasts(market_id, candidate_id)
        verified_settlements = self._verified_ledger.list_settlements(market_id, candidate_id)
        settlement_ids = {row["match_id"] for row in verified_settlements}
        def window_counts(start: datetime, end: datetime) -> tuple[int, int]:
            selected = [
                row for row in forecasts
                if start <= _aware_utc(datetime.fromisoformat(
                    row["kickoff_utc"].replace("Z", "+00:00")), "forecast kickoff") < end
            ]
            return len(selected), sum(row["match_id"] in settlement_ids for row in selected)
        baseline_total, baseline_settled = window_counts(baseline_start, baseline_end)
        recent_total, recent_settled = window_counts(recent_start, recent_end)
        if baseline_settled < minimum_samples or recent_settled < minimum_samples:
            return {
                "status": "insufficient_sample",
                "market_id": market_id,
                "candidate_id": candidate_id,
                "minimum_samples_per_window": minimum_samples,
                "baseline_window": {
                    "start_utc": baseline_start.isoformat(),
                    "end_utc": baseline_end.isoformat(),
                    "forecast_count": baseline_total,
                    "verified_settled_count": baseline_settled,
                    "coverage": baseline_settled / baseline_total if baseline_total else None,
                },
                "recent_window": {
                    "start_utc": recent_start.isoformat(),
                    "end_utc": recent_end.isoformat(),
                    "forecast_count": recent_total,
                    "verified_settled_count": recent_settled,
                    "coverage": recent_settled / recent_total if recent_total else None,
                },
                "metrics": None,
                "read_only": True,
            }
        report = ShadowPerformanceDriftAnalyzer(self._verified_ledger).analyze(
            market_id, candidate_id,
            baseline_start_utc=baseline_start,
            baseline_end_utc=baseline_end,
            recent_start_utc=recent_start,
            recent_end_utc=recent_end,
            minimum_samples=minimum_samples,
            bootstrap_replicates=bootstrap_replicates,
        )
        return {"status": "available", **report, "read_only": True}

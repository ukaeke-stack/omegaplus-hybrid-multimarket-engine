"""Validated adapter from daily report selections into the permanent ledger.

The publisher accepts only already-generated forecast selections. It does not
create fixtures, probabilities, or model confidence; those must come from the
upstream forecast pipeline with their evidence references attached.
"""
from __future__ import annotations

from datetime import date, datetime
from hashlib import sha256
import json
from typing import Iterable

from omegaplus_engine.reporting.performance_ledger import PredictionPerformanceLedger


class DailyReportPublisher:
    """Validate and persist an immutable daily report and its selections."""

    def __init__(self, ledger: PredictionPerformanceLedger) -> None:
        if not isinstance(ledger, PredictionPerformanceLedger):
            raise TypeError("ledger must be a PredictionPerformanceLedger")
        self._ledger = ledger

    def publish(
        self,
        *,
        report_date_wat: str,
        report_type: str,
        published_at_utc: datetime,
        selections: Iterable[dict],
        source_manifest: dict,
    ) -> dict:
        """Publish a daily report with stable IDs and explicit evidence links.

        A deterministic report ID is derived from the date, report type, and
        canonical selection payload. Identical retries reuse the original
        publication; any changed selection set receives a different report ID.
        """
        try:
            parsed_date = date.fromisoformat(report_date_wat)
        except (TypeError, ValueError) as exc:
            raise ValueError("report_date_wat must be an ISO calendar date") from exc
        if parsed_date.isoformat() != report_date_wat:
            raise ValueError("report_date_wat must use canonical YYYY-MM-DD format")
        if not isinstance(report_type, str) or not report_type.strip():
            raise ValueError("report_type must be non-empty")
        if not isinstance(source_manifest, dict) or not source_manifest:
            raise ValueError("source_manifest must document at least one report source")
        if not isinstance(published_at_utc, datetime) or published_at_utc.tzinfo is None:
            raise ValueError("published_at_utc must be timezone-aware")

        rows = tuple(selections)
        if not rows:
            raise ValueError("cannot publish an empty daily report")
        # Scope selection identities to the complete publication edition. A
        # revised report for the same date may legitimately retain some
        # fixtures while changing others; those selections must not collide
        # with the immutable rows in the earlier edition.
        selection_set_payload = sorted(
            (row for row in rows if isinstance(row, dict)),
            key=lambda row: (str(row.get("match_id", "")), str(row.get("market", ""))),
        )
        selection_set_fingerprint = sha256(
            json.dumps(
                selection_set_payload, sort_keys=True, separators=(",", ":"), default=str
            ).encode()
        ).hexdigest()

        normalized = []
        seen_fixtures = set()
        for index, row in enumerate(rows):
            if not isinstance(row, dict):
                raise ValueError(f"selections[{index}] must be a dictionary")
            required = (
                "match_id", "competition", "home_team", "away_team",
                "kickoff_utc", "market", "selection", "confidence_pct",
            )
            missing = [field for field in required if field not in row]
            if missing:
                raise ValueError(f"selections[{index}] missing fields: {', '.join(missing)}")
            market = row["market"]
            if report_type == "omegaplus_over25" and market != "over_2_5":
                raise ValueError("OMEGAPLUS Over 2.5 reports may contain only the over_2_5 market")
            fixture_key = (row["match_id"], market)
            if fixture_key in seen_fixtures:
                raise ValueError("daily report contains a duplicate fixture and market")
            seen_fixtures.add(fixture_key)
            source_refs = row.get("source_refs")
            if not isinstance(source_refs, list) or not source_refs:
                raise ValueError(f"selections[{index}] must include source_refs")
            stable_payload = {
                "report_date_wat": report_date_wat,
                "report_type": report_type,
                "selection_set_fingerprint": selection_set_fingerprint,
                "match_id": row["match_id"],
                "market": market,
            }
            selection_id = "sel-" + sha256(
                json.dumps(stable_payload, sort_keys=True, separators=(",", ":")).encode()
            ).hexdigest()[:24]
            normalized.append({
                "selection_id": selection_id,
                "match_id": row["match_id"],
                "competition": row["competition"],
                "home_team": row["home_team"],
                "away_team": row["away_team"],
                "kickoff_utc": row["kickoff_utc"],
                "market": market,
                "selection": row["selection"],
                "confidence_pct": row["confidence_pct"],
                "source_refs": source_refs,
            })

        publication_timestamp = published_at_utc.isoformat()
        report_payload = {
            "report_date_wat": report_date_wat,
            "report_type": report_type,
            "published_at_utc": publication_timestamp,
            "selections": normalized,
        }
        report_id = "daily-" + sha256(
            json.dumps(report_payload, sort_keys=True, separators=(",", ":"), default=str).encode()
        ).hexdigest()[:24]
        result = self._ledger.publish_report(
            report_id=report_id,
            report_date_wat=report_date_wat,
            report_type=report_type,
            published_at_utc=published_at_utc,
            selections=normalized,
            source_manifest=source_manifest,
        )
        return {**result, "selection_count": len(normalized)}

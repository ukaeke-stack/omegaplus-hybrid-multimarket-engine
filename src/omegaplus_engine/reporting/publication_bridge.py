"""Adapter from a canonical daily report envelope to the permanent ledger.

Report producers must call this only after finalizing a report for publication.
It does not generate predictions, verify fixtures, or fetch results.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Mapping


def _aware_datetime(value: object, field: str) -> datetime:
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError(f"{field} must be an ISO-8601 datetime") from exc
    else:
        raise ValueError(f"{field} must be an ISO-8601 datetime")

    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{field} must include a timezone offset")
    return parsed


def publish_prediction_report(ledger: Any, report: Mapping[str, Any]) -> dict:
    """Persist a finalized report envelope without changing its selections.

    Required report fields: report_id, report_date_wat, report_type,
    published_at_utc, selections.

    Each selection requires: selection_id, match_id, competition, home_team,
    away_team, kickoff_utc, market, selection, confidence_pct.
    """
    if not isinstance(report, Mapping):
        raise ValueError("report must be a mapping")

    required = (
        "report_id", "report_date_wat", "report_type",
        "published_at_utc", "selections",
    )
    missing = [field for field in required if field not in report]
    if missing:
        raise ValueError(f"report is missing required fields: {', '.join(missing)}")

    report_type = report["report_type"]
    report_date = report["report_date_wat"]
    if not isinstance(report_date, str):
        raise ValueError("report_date_wat must be an ISO calendar date")
    try:
        from datetime import date
        parsed_date = date.fromisoformat(report_date)
    except ValueError as exc:
        raise ValueError("report_date_wat must be an ISO calendar date") from exc
    if parsed_date.isoformat() != report_date:
        raise ValueError("report_date_wat must use canonical YYYY-MM-DD format")

    raw_selections = report["selections"]
    if not isinstance(raw_selections, (list, tuple)) or not raw_selections:
        raise ValueError("report selections must be a non-empty list")

    source_manifest = report.get("source_manifest")
    if not isinstance(source_manifest, Mapping) or not source_manifest:
        raise ValueError("source_manifest must document at least one report source")

    selections = []
    seen_fixtures = set()
    selection_fields = (
        "selection_id", "match_id", "competition", "home_team", "away_team",
        "kickoff_utc", "market", "selection", "confidence_pct",
    )
    for index, raw in enumerate(raw_selections):
        if not isinstance(raw, Mapping):
            raise ValueError(f"selection at index {index} must be a mapping")
        missing_selection = [field for field in selection_fields if field not in raw]
        if missing_selection:
            raise ValueError(
                f"selection at index {index} is missing required fields: "
                + ", ".join(missing_selection)
            )
        source_refs = raw.get("source_refs")
        if not isinstance(source_refs, (list, tuple)) or not source_refs:
            raise ValueError(f"selection at index {index} must include source_refs")
        market = raw["market"]
        if report_type == "omegaplus_over25" and market != "over_2_5":
            raise ValueError("OMEGAPLUS Over 2.5 reports may contain only the over_2_5 market")
        fixture_key = (raw["match_id"], market)
        if fixture_key in seen_fixtures:
            raise ValueError("report contains a duplicate fixture and market")
        seen_fixtures.add(fixture_key)
        selections.append({
            "selection_id": raw["selection_id"],
            "match_id": raw["match_id"],
            "competition": raw["competition"],
            "home_team": raw["home_team"],
            "away_team": raw["away_team"],
            "kickoff_utc": _aware_datetime(
                raw["kickoff_utc"], f"selections[{index}].kickoff_utc"
            ),
            "market": market,
            "selection": raw["selection"],
            "confidence_pct": raw["confidence_pct"],
            "source_refs": list(source_refs),
        })

    return ledger.publish_report(
        report_id=report["report_id"],
        report_date_wat=report["report_date_wat"],
        report_type=report["report_type"],
        published_at_utc=_aware_datetime(
            report["published_at_utc"], "published_at_utc"
        ),
        selections=selections,
        source_manifest=dict(source_manifest),
    )

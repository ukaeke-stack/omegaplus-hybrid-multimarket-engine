"""Adapter from a canonical daily report envelope to the permanent ledger.

This is an explicit integration seam. Report producers must call it only after
their report has been finalized for publication; it does not generate picks,
verify fixtures, or fetch results.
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

    Required envelope fields:
      report_id, report_date_wat, report_type, published_at_utc, selections

    Each selection requires:
      selection_id, match_id, competition, home_team, away_team, kickoff_utc,
      market, selection, confidence_pct

    Optional source_refs and source_manifest are copied into the immutable
    publication record. IDs must be assigned by the report producer and remain
    stable across retries.
    """
    if not isinstance(report, Mapping):
        raise ValueError("report must be a mapping")

    required = (
        "report_id",
        "report_date_wat",
        "report_type",
        "published_at_utc",
        "selections",
    )
    missing = [field for field in required if field not in report]
    if missing:
        raise ValueError(f"report is missing required fields: {', '.join(missing)}")

    raw_selections = report["selections"]
    if not isinstance(raw_selections, (list, tuple)) or not raw_selections:
        raise ValueError("report selections must be a non-empty list")

    selections = []
    for index, raw in enumerate(raw_selections):
        if not isinstance(raw, Mapping):
            raise ValueError(f"selection at index {index} must be a mapping")
        fields = (
            "selection_id",
            "match_id",
            "competition",
            "home_team",
            "away_team",
            "kickoff_utc",
            "market",
            "selection",
            "confidence_pct",
        )
        missing_selection = [field for field in fields if field not in raw]
        if missing_selection:
            raise ValueError(
                f"selection at index {index} is missing required fields: "
                + ", ".join(missing_selection)
            )
        selections.append(
            {
                "selection_id": raw["selection_id"],
                "match_id": raw["match_id"],
                "competition": raw["competition"],
                "home_team": raw["home_team"],
                "away_team": raw["away_team"],
                "kickoff_utc": _aware_datetime(
                    raw["kickoff_utc"], f"selections[{index}].kickoff_utc"
                ),
                "market": raw["market"],
                "selection": raw["selection"],
                "confidence_pct": raw["confidence_pct"],
                "source_refs": list(raw.get("source_refs", ())),
            }
        )

    return ledger.publish_report(
        report_id=report["report_id"],
        report_date_wat=report["report_date_wat"],
        report_type=report["report_type"],
        published_at_utc=_aware_datetime(
            report["published_at_utc"], "published_at_utc"
        ),
        selections=selections,
        source_manifest=dict(report.get("source_manifest", {})),
    )

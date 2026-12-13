"""Deterministic serialization for dataset quality reports."""

from __future__ import annotations

import json
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

from omegaplus_engine.data.quality import DatasetQualityReport


def _json_value(value):
    if isinstance(value, datetime):
        return value.isoformat().replace("+00:00", "Z")
    raise TypeError(f"Unsupported report value: {type(value).__name__}")


def report_dict(report: DatasetQualityReport) -> dict:
    """Return a JSON-compatible report with UTC timestamps."""
    return asdict(report)


def write_json_report(report: DatasetQualityReport, path: str | Path) -> Path:
    """Write stable, sorted JSON; parent directories are created explicitly."""
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(
        json.dumps(report_dict(report), default=_json_value, indent=2, sort_keys=True) + "\\n",
        encoding="utf-8",
    )
    return destination


def render_markdown_report(report: DatasetQualityReport) -> str:
    """Render a compact human-readable quality and coverage report."""
    earliest = report.earliest_kickoff.isoformat() if report.earliest_kickoff else "n/a"
    latest = report.latest_kickoff.isoformat() if report.latest_kickoff else "n/a"
    rate = "n/a" if report.over_2_5_rate is None else f"{report.over_2_5_rate:.3%}"
    lines = [
        "# Dataset quality report",
        "",
        f"- Rows: {report.row_count}",
        f"- Unique match IDs: {report.unique_match_ids}",
        f"- Duplicate fixture groups: {report.duplicate_fixture_groups}",
        f"- Conflicting fixture groups: {report.conflicting_fixture_groups}",
        f"- Competitions: {report.competition_count}",
        f"- Teams: {report.team_count}",
        f"- Over 2.5 outcomes: {report.over_2_5_count}",
        f"- Over 2.5 rate: {rate}",
        f"- Earliest kickoff (UTC): {earliest}",
        f"- Latest kickoff (UTC): {latest}",
        "",
        "## Rows by source",
        "",
        "| Source | Rows |",
        "|---|---:|",
    ]
    lines.extend(f"| {name} | {count} |" for name, count in sorted(report.source_counts.items()))
    lines.extend(["", "## Rows by competition", "", "| Competition | Rows |", "|---|---:|"])
    lines.extend(
        f"| {name} | {count} |"
        for name, count in sorted(report.competition_counts.items())
    )
    lines.append("")
    return "\\n".join(lines)


def write_markdown_report(report: DatasetQualityReport, path: str | Path) -> Path:
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(render_markdown_report(report), encoding="utf-8")
    return destination

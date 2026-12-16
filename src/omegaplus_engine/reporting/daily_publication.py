"""Canonical daily-report publication and ledger integration."""
from __future__ import annotations
import argparse
from datetime import date, datetime
import json
import os
from pathlib import Path
import tempfile
from zoneinfo import ZoneInfo
from omegaplus_engine.reporting.performance_ledger import PredictionPerformanceLedger

_WAT = ZoneInfo("Africa/Lagos")

def _datetime(value: object, field: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be an ISO-8601 timestamp string")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"{field} must be a valid ISO-8601 timestamp") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{field} must include a timezone")
    return parsed

def _required(value: object, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a non-empty string")
    return value.strip()

def _validate_source_manifest(value: object, path: str = "source_manifest") -> None:
    """Reject credential-like keys before provenance is persisted or exposed."""
    forbidden = {"api_key", "apikey", "access_token", "refresh_token", "token",
                 "password", "client_secret", "secret", "authorization", "cookie"}
    if isinstance(value, dict):
        for key, child in value.items():
            if str(key).casefold().replace("-", "_") in forbidden:
                raise ValueError(f"{path} contains a credential-like field: {key}")
            _validate_source_manifest(child, f"{path}.{key}")
    elif isinstance(value, list):
        for index, child in enumerate(value):
            _validate_source_manifest(child, f"{path}[{index}]")


def _normalize(report: dict) -> tuple[dict, list[dict]]:
    if not isinstance(report, dict):
        raise ValueError("report must be a JSON object")
    report_id = _required(report.get("report_id"), "report_id")
    report_date = _required(report.get("report_date_wat"), "report_date_wat")
    try:
        parsed_date = date.fromisoformat(report_date)
    except ValueError as exc:
        raise ValueError("report_date_wat must be an ISO calendar date") from exc
    if parsed_date.isoformat() != report_date:
        raise ValueError("report_date_wat must be an ISO calendar date")
    report_type = _required(report.get("report_type"), "report_type")
    published_at = _datetime(report.get("published_at_utc"), "published_at_utc")
    if published_at.astimezone(_WAT).date() != parsed_date:
        raise ValueError("published_at_utc must fall on report_date_wat in Africa/Lagos")
    manifest = report.get("source_manifest")
    if not isinstance(manifest, dict) or not manifest:
        raise ValueError("source_manifest must contain verified source provenance")
    _validate_source_manifest(manifest)
    items = report.get("selections")
    if not isinstance(items, list) or not items:
        raise ValueError("selections must contain at least one actual prediction")
    normalized = []
    for i, item in enumerate(items):
        if not isinstance(item, dict):
            raise ValueError(f"selections[{i}] must be an object")
        confidence = item.get("confidence_pct")
        if isinstance(confidence, bool) or not isinstance(confidence, (int, float)) or not 0 <= confidence <= 100:
            raise ValueError("confidence_pct must be numeric and within [0, 100]")
        refs = item.get("source_refs")
        if not isinstance(refs, list) or not refs or any(not isinstance(x, str) or not x.strip() for x in refs):
            raise ValueError("every selection must include at least one source reference")
        normalized.append({
            "selection_id": _required(item.get("selection_id"), f"selections[{i}].selection_id"),
            "match_id": _required(item.get("match_id"), f"selections[{i}].match_id"),
            "competition": _required(item.get("competition"), f"selections[{i}].competition"),
            "home_team": _required(item.get("home_team"), f"selections[{i}].home_team"),
            "away_team": _required(item.get("away_team"), f"selections[{i}].away_team"),
            "kickoff_utc": _datetime(item.get("kickoff_utc"), f"selections[{i}].kickoff_utc"),
            "market": _required(item.get("market"), f"selections[{i}].market"),
            "selection": _required(item.get("selection"), f"selections[{i}].selection"),
            "confidence_pct": confidence,
            "source_refs": refs,
        })
    return {"report_id": report_id, "report_date_wat": report_date,
            "report_type": report_type, "published_at_utc": published_at,
            "source_manifest": manifest}, normalized

def render_daily_report(report: dict) -> str:
    metadata, selections = _normalize(report)
    lines = [f"# {metadata['report_type']}", "",
        f"- Report ID: {metadata['report_id']}",
        f"- Nigeria date: {metadata['report_date_wat']}",
        f"- Published (UTC): {metadata['published_at_utc'].isoformat()}",
        "- Timezone: Africa/Lagos (WAT)", "",
        "| Kickoff (WAT) | Competition | Fixture | Market | Selection | Model probability |",
        "|---|---|---|---|---|---:|"]
    for item in selections:
        kickoff = item["kickoff_utc"].astimezone(_WAT).strftime("%Y-%m-%d %H:%M")
        fixture = f"{item['home_team']} vs {item['away_team']}"
        lines.append(f"| {kickoff} | {item['competition']} | {fixture} | {item['market']} | {item['selection']} | {item['confidence_pct']:.1f}% |")
    lines.extend(["", "Source manifest:", "", "~~~json",
                  json.dumps(metadata["source_manifest"], indent=2, sort_keys=True), "~~~", ""])
    return "\n".join(lines)

def publish_daily_report(report: dict, *, destination: str | Path,
                         ledger: PredictionPerformanceLedger) -> dict:
    """Record immutable ledger content before exposing the publication file.

    If file replacement fails, an identical retry reuses the ledger record.
    Changed content under an existing report ID is rejected before target changes.
    """
    if not isinstance(ledger, PredictionPerformanceLedger):
        raise TypeError("ledger must be a PredictionPerformanceLedger")
    metadata, selections = _normalize(report)
    markdown = render_daily_report(report)
    target = Path(destination)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", newline="\n",
                dir=target.parent, prefix=f".{target.name}.", suffix=".tmp", delete=False) as handle:
            temporary_path = Path(handle.name)
            handle.write(markdown)
            handle.flush()
            os.fsync(handle.fileno())
        ledger_result = ledger.publish_report(
            report_id=metadata["report_id"], report_date_wat=metadata["report_date_wat"],
            report_type=metadata["report_type"], published_at_utc=metadata["published_at_utc"],
            selections=selections, source_manifest=metadata["source_manifest"])
        os.replace(temporary_path, target)
        temporary_path = None
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)
    return {"report_id": metadata["report_id"], "publication_status": "published",
            "ledger_status": ledger_result["status"],
            "report_fingerprint": ledger_result["report_fingerprint"], "destination": str(target)}

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="omegaplus-publish-daily-report",
        description="Publish an actual generated report and record it in the append-only ledger.")
    parser.add_argument("--input", required=True, help="JSON file containing the actual generated report")
    parser.add_argument("--output", required=True, help="Markdown publication destination")
    parser.add_argument("--ledger", required=True, help="Persistent SQLite ledger path")
    args = parser.parse_args(argv)
    try:
        report = json.loads(Path(args.input).read_text(encoding="utf-8"))
        ledger = PredictionPerformanceLedger(args.ledger)
        result = publish_daily_report(report, destination=args.output, ledger=ledger)
    except (OSError, ValueError, TypeError, KeyError, json.JSONDecodeError) as exc:
        parser.exit(2, f"Publication failed: {exc}\n")
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0

if __name__ == "__main__":
    raise SystemExit(main())

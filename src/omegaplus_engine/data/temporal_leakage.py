"""Leakage diagnostics for historical prediction cutoffs, odds and result versions."""
from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import Counter
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path

from omegaplus_engine.data.availability import read_availability_ledger, version_visible_at
from omegaplus_engine.data.market_odds import load_market_quotes_csv
from omegaplus_engine.data.schema_v2 import read_v2_snapshot


def _timestamp(value: str, field: str, line: int) -> datetime:
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"prediction line {line}: {field} must be ISO-8601") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"prediction line {line}: {field} must include a timezone")
    return parsed.astimezone(timezone.utc)


def read_prediction_cutoffs(path: str | Path) -> tuple[dict[str, object], ...]:
    """Read explicit prediction events; no prediction timestamp is inferred."""
    rows = []
    with Path(path).open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        expected = ("prediction_id", "match_id", "prediction_cutoff_utc")
        if tuple(reader.fieldnames or ()) != expected:
            raise ValueError("prediction CSV header must be prediction_id,match_id,prediction_cutoff_utc")
        for line, row in enumerate(reader, start=2):
            prediction_id = (row.get("prediction_id") or "").strip()
            match_id = (row.get("match_id") or "").strip()
            if not prediction_id or not match_id:
                raise ValueError(f"prediction line {line}: prediction_id and match_id are required")
            rows.append({
                "prediction_id": prediction_id,
                "match_id": match_id,
                "cutoff": _timestamp(row.get("prediction_cutoff_utc") or "", "prediction_cutoff_utc", line),
            })
    if not rows:
        raise ValueError("prediction cutoff file contains no rows")
    ids = [row["prediction_id"] for row in rows]
    if len(ids) != len(set(ids)):
        raise ValueError("prediction_id values must be unique")
    return tuple(rows)


@dataclass(frozen=True, slots=True)
class LeakageAuditReport:
    prediction_count: int
    unknown_fixture_prediction_count: int
    prediction_after_kickoff_count: int
    predictions_with_result_visible_at_cutoff: int
    predictions_with_odds_after_cutoff: int
    predictions_with_odds_at_or_after_kickoff: int
    predictions_with_odds_retrieved_after_cutoff: int
    quote_observation_count: int
    result_version_count: int
    limitations: tuple[str, ...]


def audit_temporal_leakage(matches_path: str | Path, predictions_path: str | Path,
                           availability_path: str | Path, odds_path: str | Path) -> LeakageAuditReport:
    matches = read_v2_snapshot(matches_path)
    fixtures = {row.match_id: row for row in matches}
    predictions = read_prediction_cutoffs(predictions_path)
    availability = read_availability_ledger(availability_path)
    quotes = load_market_quotes_csv(odds_path)
    by_match: dict[str, list] = {}
    for row in availability:
        by_match.setdefault(row.match_id, []).append(row)
    odds_by_match: dict[str, list] = {}
    for quote in quotes:
        odds_by_match.setdefault(quote.match_id, []).append(quote)

    unknown = after_kickoff = result_visible = odds_after = odds_not_prematch = retrieved_late = 0
    for prediction in predictions:
        match_id = prediction["match_id"]
        cutoff = prediction["cutoff"]
        fixture = fixtures.get(match_id)
        if fixture is None:
            unknown += 1
            continue
        kickoff = fixture.kickoff_utc
        if kickoff is not None and cutoff >= kickoff.astimezone(timezone.utc):
            after_kickoff += 1
        visible = version_visible_at(
            by_match.get(match_id, ()), match_id=match_id, cutoff_utc=cutoff
        )
        if visible is not None:
            result_visible += 1
        match_quotes = odds_by_match.get(match_id, ())
        if any(q.quoted_at_utc.astimezone(timezone.utc) > cutoff for q in match_quotes):
            odds_after += 1
        if kickoff is not None and any(
            q.quoted_at_utc.astimezone(timezone.utc) >= kickoff.astimezone(timezone.utc)
            for q in match_quotes
        ):
            odds_not_prematch += 1
        if any(q.retrieved_at_utc.astimezone(timezone.utc) > cutoff for q in match_quotes):
            retrieved_late += 1

    return LeakageAuditReport(
        prediction_count=len(predictions),
        unknown_fixture_prediction_count=unknown,
        prediction_after_kickoff_count=after_kickoff,
        predictions_with_result_visible_at_cutoff=result_visible,
        predictions_with_odds_after_cutoff=odds_after,
        predictions_with_odds_at_or_after_kickoff=odds_not_prematch,
        predictions_with_odds_retrieved_after_cutoff=retrieved_late,
        quote_observation_count=len(quotes),
        result_version_count=len(availability),
        limitations=(
            "The audit tests declared timestamps; it cannot authenticate provider clocks, archive evidence, or source publication history.",
            "A quote retrieved after the prediction cutoff is flagged for review, not automatically rejected: an independently evidenced historical quote timestamp may still be valid.",
            "Rows without a kickoff timestamp cannot be checked for pre-match timing.",
            "This audit does not assess feature transformations, target leakage in derived columns, or model-training code.",
            "No prediction is certified leakage-free solely by passing this report.",
        ),
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="omegaplus-audit-temporal-leakage",
        description="Audit historical prediction cutoffs against result availability and bookmaker quote times.",
    )
    parser.add_argument("--matches", required=True, help="Canonical match v2 CSV")
    parser.add_argument("--predictions", required=True, help="CSV: prediction_id,match_id,prediction_cutoff_utc")
    parser.add_argument("--availability", required=True, help="Result availability ledger CSV")
    parser.add_argument("--odds", required=True, help="Normalized market quotes CSV")
    parser.add_argument("--output", required=True, help="JSON report destination")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        report = audit_temporal_leakage(args.matches, args.predictions, args.availability, args.odds)
        destination = Path(args.output)
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(json.dumps(asdict(report), indent=2, sort_keys=True) + "\\n", encoding="utf-8")
    except (OSError, ValueError) as exc:
        print(f"Temporal leakage audit failed: {exc}", file=sys.stderr)
        return 2
    print(f"Audited {report.prediction_count} prediction cutoffs.")
    print(f"Result-visible predictions: {report.predictions_with_result_visible_at_cutoff}")
    print(f"Odds after cutoff: {report.predictions_with_odds_after_cutoff}")
    print(f"Odds at/after kickoff: {report.predictions_with_odds_at_or_after_kickoff}")
    print(f"Report: {destination}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

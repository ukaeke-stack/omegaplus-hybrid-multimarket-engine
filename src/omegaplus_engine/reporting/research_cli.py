"""CLI for research-only Over 2.5 forecast report generation and publication."""
from __future__ import annotations

import argparse
from datetime import datetime
import json
from pathlib import Path
import sqlite3
import sys

from omegaplus_engine.data.ingest import load_matches_csv
from omegaplus_engine.reporting import (
    DailyReportPublisher,
    PredictionPerformanceLedger,
    ResearchFixture,
    generate_and_publish_research_over25_report,
)
from omegaplus_engine.strategy.contracts import StrategyCandidate


def _timestamp(value: str, field: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"{field} must be an ISO-8601 timestamp") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{field} must include a timezone offset")
    return parsed


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="omegaplus-research-over25",
        description="Generate and append a research-only Over 2.5 report from operator-supplied, rights-reviewed inputs.",
    )
    parser.add_argument("--history", required=True, type=Path, help="Canonical historical match CSV")
    parser.add_argument("--fixtures", required=True, type=Path, help="JSON array of upcoming fixtures")
    parser.add_argument("--source-manifest", required=True, type=Path, help="Reviewed source-rights JSON")
    parser.add_argument("--database", required=True, type=Path, help="Persistent SQLite ledger path")
    parser.add_argument("--fit-cutoff-utc", required=True, help="Timezone-aware ISO-8601 fit cutoff")
    parser.add_argument("--generated-at-utc", required=True, help="Timezone-aware ISO-8601 report timestamp")
    parser.add_argument("--code-version", required=True, help="Immutable application/model code version")
    parser.add_argument("--strategy-family", choices=("poisson_decay", "dixon_coles_decay"), default="poisson_decay")
    parser.add_argument("--half-life-days", type=float, default=90.0)
    parser.add_argument("--prior-strength", type=float, default=8.0)
    parser.add_argument("--rho", type=float, default=-0.05)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        history = load_matches_csv(args.history)
        fixture_payload = json.loads(args.fixtures.read_text(encoding="utf-8"))
        if not isinstance(fixture_payload, list):
            raise ValueError("fixtures JSON root must be an array")
        fixtures = []
        for index, item in enumerate(fixture_payload):
            if not isinstance(item, dict):
                raise ValueError(f"fixtures[{index}] must be an object")
            fixture_data = dict(item)
            fixture_data["kickoff_utc"] = _timestamp(fixture_data.get("kickoff_utc", ""), f"fixtures[{index}].kickoff_utc")
            fixtures.append(ResearchFixture(**fixture_data))
        source_manifest = json.loads(args.source_manifest.read_text(encoding="utf-8"))
        if not isinstance(source_manifest, dict):
            raise ValueError("source manifest JSON root must be an object")

        parameters = {"half_life_days": args.half_life_days, "prior_strength": args.prior_strength}
        if args.strategy_family == "dixon_coles_decay":
            parameters["rho"] = args.rho
        candidate = StrategyCandidate(
            market_id="over_2_5",
            strategy_family=args.strategy_family,
            parameters=parameters,
            code_version=args.code_version,
            hypothesis="Research-only time-decayed venue-split Over 2.5 model.",
        )
        args.database.parent.mkdir(parents=True, exist_ok=True)
        result = generate_and_publish_research_over25_report(
            history,
            fixtures,
            candidate,
            fit_cutoff_utc=_timestamp(args.fit_cutoff_utc, "fit_cutoff_utc"),
            generated_at_utc=_timestamp(args.generated_at_utc, "generated_at_utc"),
            source_manifest=source_manifest,
            publisher=DailyReportPublisher(PredictionPerformanceLedger(args.database)),
        )
    except (OSError, UnicodeError, json.JSONDecodeError, ValueError, TypeError, sqlite3.Error) as exc:
        print(json.dumps({"status": "error", "error": str(exc)}, sort_keys=True), file=sys.stderr)
        return 2

    print(json.dumps(result, sort_keys=True, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

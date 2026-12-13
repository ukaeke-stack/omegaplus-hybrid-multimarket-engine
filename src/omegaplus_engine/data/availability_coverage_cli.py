"""Report source-backed result-availability coverage for canonical fixtures."""
from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path

from omegaplus_engine.data.availability import (
    audit_availability_coverage,
    read_availability_ledger,
)
from omegaplus_engine.data.schema_v2 import read_v2_snapshot


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="omegaplus-report-availability-coverage",
        description="Measure fixture coverage by evidenced result-availability records.",
    )
    parser.add_argument("--matches", required=True, help="Canonical match v2 CSV")
    parser.add_argument("--availability", required=True, help="Result availability ledger CSV")
    parser.add_argument("--output", required=True, help="JSON report destination")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        matches = read_v2_snapshot(args.matches)
        ledger = read_availability_ledger(args.availability)
        report = audit_availability_coverage(
            (row.match_id for row in matches),
            ledger,
        )
        payload = asdict(report) | {"coverage_rate": report.coverage_rate}
        destination = Path(args.output)
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(
            json.dumps(payload, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
    except (OSError, ValueError) as exc:
        print(f"Availability coverage report failed: {exc}", file=sys.stderr)
        return 2

    print(
        f"Availability coverage: {report.covered_fixture_count}/"
        f"{report.fixture_count} ({report.coverage_rate:.1%})"
    )
    print(f"Report: {destination}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

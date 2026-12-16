"""CLI for publishing finalized prediction report envelopes to SQLite."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
import sqlite3

from omegaplus_engine.reporting import PredictionPerformanceLedger, publish_prediction_report


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="omegaplus-publish-report",
        description=(
            "Append a finalized prediction report JSON envelope to the "
            "persistent OMEGAPLUS performance ledger."
        ),
    )
    parser.add_argument("--input", required=True, type=Path, help="Finalized report JSON file")
    parser.add_argument(
        "--database", required=True, type=Path,
        help="Persistent SQLite database path; parent directories are created",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        payload = json.loads(args.input.read_text(encoding="utf-8"))
        if not isinstance(payload, dict):
            raise ValueError("report JSON root must be an object")
        args.database.parent.mkdir(parents=True, exist_ok=True)
        ledger = PredictionPerformanceLedger(args.database)
        result = publish_prediction_report(ledger, payload)
    except (OSError, UnicodeError, json.JSONDecodeError, ValueError, TypeError, sqlite3.Error) as exc:
        print(
            json.dumps({"status": "error", "error": str(exc)}, sort_keys=True),
            file=sys.stderr,
        )
        return 2

    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

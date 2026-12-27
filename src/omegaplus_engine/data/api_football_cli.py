"""CLI for importing completed API-Football results into the local match store."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
import sys

from omegaplus_engine.data.api_football import (
    ApiFootballClient,
    ApiFootballError,
    import_completed_fixtures,
)
from omegaplus_engine.data.match_store import CanonicalMatchStore
from omegaplus_engine.data.results_ingestion_ledger import ResultsIngestionRunLedger
from omegaplus_engine.data.provider_authorization import load_provider_authorization


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="omegaplus-api-football-import",
        description="Import completed API-Football results for one calendar date in a selected timezone.",
    )
    parser.add_argument("--date", required=True, help="Fixture date in YYYY-MM-DD format")
    parser.add_argument("--authorization-file", help="Human-reviewed provider rights authorization JSON file")
    parser.add_argument(
        "--timezone", default="Africa/Lagos",
        help="IANA timezone used to interpret the requested date (default: Africa/Lagos)",
    )
    parser.add_argument(
        "--database",
        default=os.getenv("OMEGAPLUS_MATCH_DB", "omegaplus-matches.sqlite"),
        help="SQLite database path (default: OMEGAPLUS_MATCH_DB or local file)",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    store = ledger = None
    try:
        if not args.authorization_file:
            raise ValueError("authorization-file is required for provider collection")
        authorization = load_provider_authorization(
            args.authorization_file, expected_source_name="api-football"
        )
        now = datetime.now(timezone.utc)
        authorization.authorize(source_name="api-football", competition="*", purpose="collection", at_utc=now)
        authorization.authorize(source_name="api-football", competition="*", purpose="retention", at_utc=now)
        client = ApiFootballClient()
        store = CanonicalMatchStore(args.database)
        ledger = ResultsIngestionRunLedger(args.database)
        report = import_completed_fixtures(
            client, store, args.date, timezone_name=args.timezone, run_ledger=ledger,
            authorization=authorization,
        )
    except (ApiFootballError, OSError, ValueError) as exc:
        print(f"API-Football import failed: {exc}", file=sys.stderr)
        return 2
    finally:
        if ledger is not None:
            ledger.close()
        if store is not None:
            store.close()
    print(json.dumps(report, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

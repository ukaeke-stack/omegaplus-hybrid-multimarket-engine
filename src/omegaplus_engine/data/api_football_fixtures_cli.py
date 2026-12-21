"""CLI for importing API-Football fixture observations without fabricated scores."""
from __future__ import annotations

import argparse
import json
import os
import sys

from omegaplus_engine.data.api_football import (
    ApiFootballClient,
    ApiFootballError,
    import_fixture_observations,
)
from omegaplus_engine.data.api_football_result_poller import PROVIDER_ID
from omegaplus_engine.data.fixture_candidate_registry import FixtureCandidateRegistry
from omegaplus_engine.data.fixture_discovery import propose_fixture_observations
from omegaplus_engine.data.fixture_store import CanonicalFixtureStore


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="omegaplus-api-football-fixtures",
        description="Import scheduled/live fixture observations for a local calendar date.",
    )
    parser.add_argument("--date", required=True, help="Fixture date in YYYY-MM-DD format")
    parser.add_argument(
        "--timezone",
        default="Africa/Lagos",
        help="IANA timezone used to interpret the requested calendar date (default: Africa/Lagos)",
    )
    parser.add_argument(
        "--propose-candidates",
        action="store_true",
        help="Create unapproved fixture-review proposals from newly retrieved scheduled observations",
    )
    parser.add_argument(
        "--candidate-database",
        default=os.getenv(
            "OMEGAPLUS_FIXTURE_CANDIDATE_DB", "omegaplus-fixture-candidates.sqlite"
        ),
        help="Separate candidate review database",
    )
    parser.add_argument(
        "--candidate-observed-after",
        help="Required timezone-aware ISO-8601 lower bound for proposal source observations",
    )
    parser.add_argument(
        "--database",
        default=os.getenv("OMEGAPLUS_FIXTURE_DB", "omegaplus-fixtures.sqlite"),
        help="SQLite database path (default: OMEGAPLUS_FIXTURE_DB or local file)",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    store = None
    candidates = None
    try:
        if args.propose_candidates and not args.candidate_observed_after:
            raise ValueError("--candidate-observed-after is required with --propose-candidates")
        client = ApiFootballClient()
        store = CanonicalFixtureStore(args.database)
        ingestion = import_fixture_observations(
            client, store, args.date, timezone_name=args.timezone
        )
        report = {
            "ingestion": ingestion,
            "quality_audit": store.quality_report(),
        }
        if args.propose_candidates:
            from datetime import datetime
            candidates = FixtureCandidateRegistry(args.candidate_database)
            proposed = propose_fixture_observations(
                store.all_observations(),
                candidates,
                observed_after_utc=datetime.fromisoformat(
                    args.candidate_observed_after.replace("Z", "+00:00")
                ),
            )
            report["candidate_proposals"] = proposed
            report["pending_review_count"] = len(
                candidates.pending(provider_id=PROVIDER_ID)
            )
    except (ApiFootballError, OSError, ValueError) as exc:
        print(f"API-Football fixture import failed: {exc}", file=sys.stderr)
        return 2
    finally:
        if store is not None:
            store.close()
    print(json.dumps(report, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

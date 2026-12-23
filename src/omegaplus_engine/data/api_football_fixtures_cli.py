"""CLI for importing API-Football fixture observations without fabricated scores."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
import sys

from omegaplus_engine.data.api_football import (
    ApiFootballClient,
    ApiFootballError,
    import_fixture_observations,
)
from omegaplus_engine.data.fixture_store import CanonicalFixtureStore
from omegaplus_engine.data.provider_entity_candidate_store import ProviderEntityCandidateStore
from omegaplus_engine.data.entity_mapping_store import EntityMappingStore
from omegaplus_engine.data.provider_authorization import load_provider_authorization


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="omegaplus-api-football-fixtures",
        description="Import scheduled/live fixture observations for a local calendar date.",
    )
    parser.add_argument("--date", required=True, help="Fixture date in YYYY-MM-DD format")
    parser.add_argument("--authorization-file", help="Human-reviewed provider rights authorization JSON file")
    parser.add_argument(
        "--timezone",
        default="Africa/Lagos",
        help="IANA timezone used to interpret the requested calendar date (default: Africa/Lagos)",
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
    candidate_store = None
    mapping_store = None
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
        store = CanonicalFixtureStore(args.database)
        candidate_store = ProviderEntityCandidateStore(args.database)
        mapping_store = EntityMappingStore(args.database)
        ingestion = import_fixture_observations(
            client, store, args.date, timezone_name=args.timezone,
            authorization=authorization, entity_candidate_store=candidate_store,
            entity_mapping_store=mapping_store,
        )
        report = {
            "ingestion": ingestion,
            "quality_audit": store.quality_report(),
        }
    except (ApiFootballError, OSError, ValueError) as exc:
        print(f"API-Football fixture import failed: {exc}", file=sys.stderr)
        return 2
    finally:
        if store is not None:
            store.close()
        if candidate_store is not None:
            candidate_store.close()
        if mapping_store is not None:
            mapping_store.close()
    print(json.dumps(report, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

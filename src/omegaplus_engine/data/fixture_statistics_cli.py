"""Bounded API-Football statistics backfill from already imported completed results."""
from __future__ import annotations

import argparse
from datetime import date, datetime, timezone
import json
import os
import sys
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from omegaplus_engine.data.api_football import ApiFootballClient, ApiFootballError
from omegaplus_engine.data.fixture_statistics import (
    FixtureStatisticsStore,
    import_fixture_statistics,
)
from omegaplus_engine.data.match_store import CanonicalMatchStore
from omegaplus_engine.data.provider_authorization import load_provider_authorization


def _requested_date(value: str) -> date:
    try:
        parsed = date.fromisoformat(value)
    except (TypeError, ValueError) as exc:
        raise ValueError("date must use YYYY-MM-DD format") from exc
    if parsed.isoformat() != value:
        raise ValueError("date must use YYYY-MM-DD format")
    return parsed


def _completed_fixture_ids(
    observations: list[dict[str, object]],
    *,
    requested_date: date,
    timezone_name: str,
) -> tuple[list[int], int]:
    try:
        zone = ZoneInfo(timezone_name)
    except (ZoneInfoNotFoundError, TypeError) as exc:
        raise ValueError("timezone_name must be a valid IANA timezone") from exc

    latest_by_match: dict[str, dict[str, object]] = {}
    for row in observations:
        match_id = row.get("match_id")
        if not isinstance(match_id, str) or not match_id.startswith("api-football:"):
            continue
        if row.get("source") != "api-football":
            continue
        previous = latest_by_match.get(match_id)
        retrieved = str(row.get("retrieved_at_utc", ""))
        if previous is None or retrieved > str(previous.get("retrieved_at_utc", "")):
            latest_by_match[match_id] = row
        elif retrieved == str(previous.get("retrieved_at_utc", "")):
            previous_fingerprint = previous.get("observation_fingerprint")
            current_fingerprint = row.get("observation_fingerprint")
            if previous_fingerprint != current_fingerprint:
                raise ValueError(
                    f"completed result {match_id} has conflicting observations "
                    "with the same retrieval timestamp"
                )

    candidates: list[tuple[datetime, int]] = []
    invalid_ids = 0
    for match_id, row in latest_by_match.items():
        raw_id = match_id.removeprefix("api-football:")
        if not raw_id.isdigit() or int(raw_id) <= 0:
            invalid_ids += 1
            continue
        kickoff_text = row.get("kickoff_utc")
        if not isinstance(kickoff_text, str):
            raise ValueError(f"completed result {match_id} has an invalid kickoff timestamp")
        try:
            kickoff = datetime.fromisoformat(kickoff_text.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError(f"completed result {match_id} has an invalid kickoff timestamp") from exc
        if kickoff.tzinfo is None or kickoff.utcoffset() is None:
            raise ValueError(f"completed result {match_id} kickoff timestamp is not timezone-aware")
        if kickoff.astimezone(zone).date() == requested_date:
            candidates.append((kickoff, int(raw_id)))
    candidates.sort(key=lambda item: (item[0], item[1]))
    return [fixture_id for _, fixture_id in candidates], invalid_ids


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="omegaplus-api-football-statistics",
        description="Backfill per-fixture statistics for completed results already in the local match store.",
    )
    parser.add_argument("--date", required=True, help="Completed fixture date in YYYY-MM-DD")
    parser.add_argument("--authorization-file", help="Human-reviewed provider rights authorization JSON file (required for collection)")
    parser.add_argument(
        "--timezone", default="Africa/Lagos",
        help="IANA timezone used for the requested calendar date (default: Africa/Lagos)",
    )
    parser.add_argument(
        "--match-database",
        default=os.getenv("OMEGAPLUS_MATCH_DB", "omegaplus-matches.sqlite"),
        help="Existing completed-results database",
    )
    parser.add_argument(
        "--statistics-database",
        default=os.getenv("OMEGAPLUS_STATISTICS_DB", "omegaplus-statistics.sqlite"),
        help="Append-only statistics observation database",
    )
    parser.add_argument("--offset", type=int, default=0, help="Zero-based fixture offset for bounded batches")
    parser.add_argument("--limit", type=int, default=50, help="Batch size, maximum 50 provider fixture requests")
    parser.add_argument(
        "--include-halves", action="store_true",
        help="Request provider half-specific statistics where supported",
    )
    parser.add_argument(
        "--dry-run", action="store_true",
        help="List eligible fixture counts without calling API-Football or requiring its key",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    match_store = statistics_store = None
    try:
        requested = _requested_date(args.date)
        if isinstance(args.offset, bool) or args.offset < 0:
            raise ValueError("offset must be a non-negative integer")
        if isinstance(args.limit, bool) or not 1 <= args.limit <= 50:
            raise ValueError("limit must be between 1 and 50")
        # Validate timezone before opening databases or making provider calls.
        try:
            ZoneInfo(args.timezone)
        except ZoneInfoNotFoundError as exc:
            raise ValueError("timezone must be a valid IANA timezone") from exc

        match_store = CanonicalMatchStore(args.match_database)
        fixture_ids, invalid_ids = _completed_fixture_ids(
            match_store.all_observations(),
            requested_date=requested,
            timezone_name=args.timezone,
        )
        selected = fixture_ids[args.offset:args.offset + args.limit]
        has_more = args.offset + len(selected) < len(fixture_ids)
        report: dict[str, object] = {
            "requested_date": requested.isoformat(),
            "timezone": args.timezone,
            "completed_fixture_ids_available": len(fixture_ids),
            "invalid_provider_fixture_ids_skipped": invalid_ids,
            "offset": args.offset,
            "limit": args.limit,
            "fixture_ids_selected": len(selected),
            "has_more": has_more,
            "dry_run": args.dry_run,
        }
        if args.dry_run or not selected:
            report["statistics_import"] = {
                "fixtures_requested": 0,
                "provider_requests": 0,
                "fixtures_without_statistics": 0,
                "partial_team_responses": 0,
                "observations_new": 0,
                "observations_reused": 0,
            }
        else:
            if not args.authorization_file:
                raise ValueError("authorization-file is required for statistics collection")
            authorization = load_provider_authorization(
                args.authorization_file, expected_source_name="api-football"
            )
            latest_by_match: dict[str, dict[str, object]] = {}
            for row in match_store.all_observations():
                match_id = row.get("match_id")
                if isinstance(match_id, str) and row.get("source") == "api-football":
                    previous = latest_by_match.get(match_id)
                    if previous is None or str(row.get("retrieved_at_utc", "")) > str(previous.get("retrieved_at_utc", "")):
                        latest_by_match[match_id] = row
            authorization_time = datetime.now(timezone.utc)
            competition_by_fixture: dict[int, str] = {}
            for fixture_id in selected:
                row = latest_by_match.get(f"api-football:{fixture_id}")
                competition = row.get("competition") if row else None
                if not isinstance(competition, str) or not competition.strip():
                    raise ValueError(f"fixture {fixture_id} has no verified competition; statistics collection refused")
                competition_by_fixture[fixture_id] = competition.strip()
                authorization.authorize(
                    source_name="api-football", competition=competition,
                    purpose="collection", at_utc=authorization_time,
                )
                authorization.authorize(
                    source_name="api-football", competition=competition,
                    purpose="retention", at_utc=authorization_time,
                )
            client = ApiFootballClient()
            statistics_store = FixtureStatisticsStore(args.statistics_database)
            report["statistics_import"] = import_fixture_statistics(
                client,
                statistics_store,
                selected,
                max_fixtures=args.limit,
                include_halves=args.include_halves,
                authorization=authorization,
                competition_by_fixture=competition_by_fixture,
            )
    except (ApiFootballError, OSError, ValueError, ZoneInfoNotFoundError) as exc:
        print(f"API-Football statistics import failed: {exc}", file=sys.stderr)
        return 2
    finally:
        if statistics_store is not None:
            statistics_store.close()
        if match_store is not None:
            match_store.close()
    print(json.dumps(report, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

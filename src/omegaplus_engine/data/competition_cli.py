"""CLI for discovering API-Football competition catalogue coverage."""
from __future__ import annotations

import argparse
import json
import sys

from omegaplus_engine.data.api_football import ApiFootballClient, ApiFootballError
from omegaplus_engine.data.competition_catalog import (audit_historical_season_coverage, coverage_report, discover_competitions)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="omegaplus-api-football-competitions",
        description="Discover provider-listed competitions; does not assert plan entitlement.",
    )
    parser.add_argument("--country", help="Optional provider country filter, e.g. Nigeria")
    parser.add_argument("--season", type=int, help="Optional season year, e.g. 2025")
    parser.add_argument("--max-pages", type=int, default=100)
    parser.add_argument("--required-seasons", help="Comma-separated season years, e.g. 2022,2023,2024,2025")
    parser.add_argument("--target-country", help="Country name for the historical coverage target")
    parser.add_argument("--target-name-term", action="append", default=[], help="Competition-name substring; repeat for alternatives")
    args = parser.parse_args(argv)
    try:
        client = ApiFootballClient()
        competitions = discover_competitions(
            client, country=args.country, season=args.season, max_pages=args.max_pages
        )
        report = {"catalogue": coverage_report(competitions)}
        if args.required_seasons:
            try:
                seasons = tuple(int(value.strip()) for value in args.required_seasons.split(","))
            except ValueError as exc:
                raise ValueError("--required-seasons must be comma-separated years") from exc
            report["historical_season_audit"] = audit_historical_season_coverage(
                competitions, required_seasons=seasons,
                country=args.target_country, name_terms=tuple(args.target_name_term),
            )
        print(json.dumps(report, sort_keys=True))
        return 0
    except (ApiFootballError, OSError, ValueError) as exc:
        print(f"Competition discovery failed: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())

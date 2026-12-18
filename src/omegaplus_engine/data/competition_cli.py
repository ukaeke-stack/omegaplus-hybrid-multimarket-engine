"""CLI for discovering API-Football competition catalogue coverage."""
from __future__ import annotations

import argparse
import json
import sys

from omegaplus_engine.data.api_football import ApiFootballClient, ApiFootballError
from omegaplus_engine.data.competition_catalog import coverage_report, discover_competitions


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="omegaplus-api-football-competitions",
        description="Discover provider-listed competitions; does not assert plan entitlement.",
    )
    parser.add_argument("--country", help="Optional provider country filter, e.g. Nigeria")
    parser.add_argument("--season", type=int, help="Optional season year, e.g. 2025")
    parser.add_argument("--max-pages", type=int, default=100)
    args = parser.parse_args(argv)
    try:
        client = ApiFootballClient()
        competitions = discover_competitions(
            client, country=args.country, season=args.season, max_pages=args.max_pages
        )
        print(json.dumps(coverage_report(competitions), sort_keys=True))
        return 0
    except (ApiFootballError, OSError, ValueError) as exc:
        print(f"Competition discovery failed: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())

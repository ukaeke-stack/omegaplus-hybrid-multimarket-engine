"""CLI for one historical The Odds API v4 snapshot."""
from __future__ import annotations

import argparse
import csv
import json
import sys
from datetime import datetime
from pathlib import Path

from omegaplus_engine.data.odds_api_adapter import OddsApiHistoricalSnapshotAdapter
from omegaplus_engine.data.ingest import load_matches_csv
from omegaplus_engine.data.odds_pipeline import import_registered_odds_snapshot
from omegaplus_engine.data.schema_v2 import (
    V2_COLUMNS,
    V2_LEGACY_COLUMNS,
    read_v2_snapshot,
)


def load_crosswalk_matches(path: str):
    """Read either legacy v1 or provenance-preserving canonical v2 match CSV."""
    with open(path, "r", encoding="utf-8-sig", newline="") as handle:
        header = next(csv.reader(handle), [])
    if tuple(header) in (V2_COLUMNS, V2_LEGACY_COLUMNS):
        return read_v2_snapshot(path)
    return load_matches_csv(path)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="omegaplus-import-historical-odds",
        description="Fetch and archive one historical bookmaker odds snapshot.",
    )
    parser.add_argument("--sport", required=True, help="Provider sport key, e.g. soccer_epl")
    parser.add_argument("--regions", required=True, help="Comma-separated provider regions")
    parser.add_argument("--markets", required=True, help="Comma-separated market keys")
    parser.add_argument("--date", required=True, help="Requested UTC ISO-8601 snapshot time")
    parser.add_argument("--registry", required=True)
    parser.add_argument("--cache", required=True, help="Raw response cache path")
    parser.add_argument("--output", required=True, help="Normalized quote output directory")
    parser.add_argument(
        "--matches",
        help="Canonical match CSV; enables strict provider-event crosswalking",
    )
    parser.add_argument(
        "--team-aliases",
        help="Optional JSON object mapping provider team names to canonical names",
    )
    parser.add_argument("--timeout", type=float, default=30.0)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        requested = datetime.fromisoformat(args.date.replace("Z", "+00:00"))
        adapter = OddsApiHistoricalSnapshotAdapter(
            args.sport,
            args.regions,
            args.markets,
            requested,
            args.cache,
            timeout=args.timeout,
        )
        canonical_matches = (
            load_crosswalk_matches(args.matches) if args.matches else None
        )
        aliases = None
        if args.team_aliases:
            aliases = json.loads(
                Path(args.team_aliases).read_text(encoding="utf-8")
            )
            if not isinstance(aliases, dict):
                raise ValueError("--team-aliases must contain a JSON object")
        count, quotes_path, manifest_path = import_registered_odds_snapshot(
            adapter,
            args.registry,
            args.output,
            canonical_matches=canonical_matches,
            team_aliases=aliases,
        )
    except (OSError, RuntimeError, ValueError) as exc:
        print(f"Historical odds import failed: {exc}", file=sys.stderr)
        return 2
    print(f"Imported {count} bookmaker quote observations.")
    print(f"Raw response cache: {args.cache}")
    print(f"Normalized quotes: {quotes_path}")
    print(f"Manifest: {manifest_path}")
    print("Historical odds access requires an eligible paid provider plan.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Run the reviewed expected-vs-observed fixture and market coverage audit."""
from __future__ import annotations
import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path
from omegaplus_engine.data.fixture_coverage_audit import (
    ExpectedCompetitionSeason, FixtureMarketObservation, audit_fixture_market_coverage,
)

def _load_json(path: str):
    with Path(path).open("r", encoding="utf-8") as handle:
        return json.load(handle)

def _parse_inventory(payload):
    if not isinstance(payload, list):
        raise ValueError("inventory JSON root must be an array")
    result = []
    for index, row in enumerate(payload):
        if not isinstance(row, dict) or set(row) != {"competition_id", "season_id", "fixture_ids"}:
            raise ValueError(f"inventory row {index} must contain exactly competition_id, season_id, fixture_ids")
        if not isinstance(row["competition_id"], str) or not isinstance(row["season_id"], str):
            raise ValueError(f"inventory row {index}: competition_id and season_id must be strings")
        if not isinstance(row["fixture_ids"], list) or any(not isinstance(x, str) for x in row["fixture_ids"]):
            raise ValueError(f"inventory row {index}: fixture_ids must be an array of strings")
        result.append(ExpectedCompetitionSeason(
            competition_id=row["competition_id"], season_id=row["season_id"],
            fixture_ids=tuple(row["fixture_ids"]),
        ))
    return result

def _parse_observations(payload):
    if not isinstance(payload, list):
        raise ValueError("observations JSON root must be an array")
    required = {"source_id", "competition_id", "season_id", "provider_fixture_id",
                "canonical_fixture_id", "has_final_result"}
    allowed = required | {"available_markets", "identity_resolved", "conflict_flag"}
    result = []
    for index, row in enumerate(payload):
        if not isinstance(row, dict) or not required.issubset(row) or not set(row).issubset(allowed):
            raise ValueError(f"observation row {index} has missing or unknown fields")
        for field in ("source_id", "competition_id", "season_id", "provider_fixture_id"):
            if not isinstance(row[field], str):
                raise ValueError(f"observation row {index}: {field} must be a string")
        if row["canonical_fixture_id"] is not None and not isinstance(row["canonical_fixture_id"], str):
            raise ValueError(f"observation row {index}: canonical_fixture_id must be a string or null")
        markets = row.get("available_markets", [])
        if not isinstance(markets, list) or any(not isinstance(x, str) for x in markets):
            raise ValueError(f"observation row {index}: available_markets must be an array of strings")
        for flag in ("has_final_result", "identity_resolved", "conflict_flag"):
            if flag in row and type(row[flag]) is not bool:
                raise ValueError(f"observation row {index}: {flag} must be boolean")
        result.append(FixtureMarketObservation(
            source_id=row["source_id"], competition_id=row["competition_id"],
            season_id=row["season_id"], provider_fixture_id=row["provider_fixture_id"],
            canonical_fixture_id=row["canonical_fixture_id"],
            has_final_result=row["has_final_result"],
            available_markets=frozenset(markets),
            identity_resolved=row.get("identity_resolved", True),
            conflict_flag=row.get("conflict_flag", False),
        ))
    return result

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="omegaplus-audit-fixture-market-coverage",
        description="Compare provider observations with a reviewed fixture inventory.",
    )
    parser.add_argument("--inventory", required=True, help="Reviewed expected fixture inventory JSON")
    parser.add_argument("--observations", required=True, help="Provider observation JSON")
    parser.add_argument("--markets", required=True, nargs="+", help="Required market keys")
    parser.add_argument("--output", required=True, help="JSON report destination")
    return parser

def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        inventory = _parse_inventory(_load_json(args.inventory))
        observations = _parse_observations(_load_json(args.observations))
        report = audit_fixture_market_coverage(
            inventory, observations, required_markets=args.markets,
        )
        destination = Path(args.output)
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(
            json.dumps([asdict(item) for item in report], indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
    except (OSError, ValueError, TypeError, json.JSONDecodeError) as exc:
        print(f"Fixture/market coverage audit failed: {exc}", file=sys.stderr)
        return 2
    expected = sum(item.expected_fixtures for item in report)
    observed = sum(item.observed_fixtures for item in report)
    print(f"Canonical fixture coverage: {observed}/{expected}")
    print(f"Competition-seasons audited: {len(report)}")
    print(f"Report: {destination}")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
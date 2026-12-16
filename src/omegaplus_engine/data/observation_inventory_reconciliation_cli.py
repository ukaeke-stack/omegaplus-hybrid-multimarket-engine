"""CLI for explicit source-observation to competition-inventory reconciliation."""
from __future__ import annotations
import argparse
import json
import sys
from pathlib import Path

from omegaplus_engine.data.competition_inventory import load_competition_inventory
from omegaplus_engine.data.coverage_audit import load_registered_source_ids
from omegaplus_engine.data.observation_inventory_reconciliation import (
    assess_observation_coverage,
    load_observation_mappings,
)
from omegaplus_engine.data.source_coverage import load_source_coverage

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="omegaplus-reconcile-observations", description="Reconcile exact observed source labels to reviewed competition inventory mappings.")
    parser.add_argument("--observations", required=True, help="Source observation audit JSON")
    parser.add_argument("--inventory", required=True, help="Global competition inventory JSON")
    parser.add_argument("--coverage", required=True, help="Source competition coverage JSON")
    parser.add_argument("--sources", required=True, help="Registered source definitions JSON")
    parser.add_argument("--mappings", required=True, help="Explicit reviewed observation mapping JSON")
    parser.add_argument("--output", help="Optional output JSON path")
    return parser

def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        observation_report = json.loads(Path(args.observations).read_text(encoding="utf-8"))
        inventory = load_competition_inventory(args.inventory)
        known_sources = load_registered_source_ids(args.sources)
        coverage = load_source_coverage(args.coverage, known_source_ids=known_sources, known_competition_ids=set(inventory))
        mappings = load_observation_mappings(args.mappings, known_source_ids=set(coverage), known_competition_ids=set(inventory))
        report = assess_observation_coverage(observation_report, inventory, coverage, mappings)
        rendered = json.dumps(report, indent=2, ensure_ascii=False, sort_keys=True) + "\\n"
        if args.output:
            Path(args.output).write_text(rendered, encoding="utf-8")
    except (OSError, ValueError, TypeError, json.JSONDecodeError) as exc:
        print(f"Observation reconciliation failed: {exc}", file=sys.stderr)
        return 2
    print(rendered, end="")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())

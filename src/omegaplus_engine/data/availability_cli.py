"""Command-line entry point for registered result-availability evidence imports."""
from __future__ import annotations

import argparse
import sys

from omegaplus_engine.data.adapters import AvailabilityCsvAdapter
from omegaplus_engine.data.pipeline import import_registered_availability


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="omegaplus-import-availability",
        description="Import a source-attributed result-availability evidence CSV.",
    )
    parser.add_argument("--source-id", required=True, help="Registered provider identifier")
    parser.add_argument("--input", required=True, help="Path to availability ledger CSV")
    parser.add_argument("--registry", required=True, help="Path to source registry JSON")
    parser.add_argument("--output", required=True, help="Directory for ledger and manifest")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    adapter = AvailabilityCsvAdapter(args.source_id, args.input)
    try:
        result = import_registered_availability(adapter, args.registry, args.output)
    except (OSError, ValueError) as exc:
        print(f"Availability import failed: {exc}", file=sys.stderr)
        return 2
    print(f"Imported {result.row_count} availability evidence records.")
    print(f"Ledger: {result.ledger_path}")
    print(f"Manifest: {result.manifest_path}")
    print("Note: manifest integrity does not independently authenticate referenced evidence.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

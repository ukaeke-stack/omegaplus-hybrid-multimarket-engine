"""Command-line entry point for reproducible historical CSV imports."""
from __future__ import annotations

import argparse
import sys

from omegaplus_engine.data.adapters import CanonicalCsvAdapter
from omegaplus_engine.data.pipeline import import_registered_source


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="omegaplus-import",
        description="Import a canonical historical match CSV from an enabled source.",
    )
    parser.add_argument("--source-id", required=True, help="Registered source identifier")
    parser.add_argument("--input", required=True, help="Path to canonical CSV input")
    parser.add_argument("--registry", required=True, help="Path to source registry JSON")
    parser.add_argument("--output", required=True, help="Directory for manifest and reports")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    adapter = CanonicalCsvAdapter(args.source_id, args.input)
    try:
        result = import_registered_source(adapter, args.registry, args.output)
    except (OSError, ValueError) as exc:
        print(f"Import failed: {exc}", file=sys.stderr)
        return 2
    print(f"Imported {result.row_count} match records.")
    print(f"Manifest: {result.manifest_path}")
    print(f"Quality JSON: {result.quality_json_path}")
    print(f"Quality Markdown: {result.quality_markdown_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

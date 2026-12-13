"""CLI for cached OpenLigaDB season imports."""
from __future__ import annotations

import argparse
import sys

from omegaplus_engine.data.openligadb import OpenLigaDBSeasonAdapter
from omegaplus_engine.data.pipeline import import_registered_source


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="omegaplus-import-openligadb",
        description="Cache and import one OpenLigaDB league-season response.",
    )
    parser.add_argument("--league-shortcut", required=True)
    parser.add_argument("--season", required=True, type=int)
    parser.add_argument("--registry", required=True)
    parser.add_argument("--cache", required=True, help="Immutable raw-response cache path")
    parser.add_argument(
        "--output", required=True, help="Normalized dataset and audit output directory"
    )
    parser.add_argument("--timeout", type=float, default=20.0)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        adapter = OpenLigaDBSeasonAdapter(
            args.league_shortcut, args.season, args.cache, timeout=args.timeout
        )
        result = import_registered_source(adapter, args.registry, args.output)
    except (OSError, RuntimeError, ValueError) as exc:
        print(f"OpenLigaDB import failed: {exc}", file=sys.stderr)
        return 2
    print(f"Imported {result.row_count} finished match records.")
    print(f"Raw cached response: {args.cache}")
    print(f"Normalized dataset: {result.dataset_path}")
    print(f"Manifest: {result.manifest_path}")
    print(f"Quality report: {result.quality_markdown_path}")
    print("Warning: provider response history is not immutable; this is not strict as-of evidence.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

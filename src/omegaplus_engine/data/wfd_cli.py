"""CLI for importing a locally obtained, checksum-verified WFD release."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import sys

from omegaplus_engine.data.wfd_pipeline import import_registered_wfd_release


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="omegaplus-import-wfd",
        description="Import a WFD CSV release while preserving date precision and row licences.",
    )
    parser.add_argument("--input", required=True, help="Local WFD v1.0.0 CSV file")
    parser.add_argument(
        "--expected-sha256",
        required=True,
        help="Independently verified SHA-256 digest for the exact release file",
    )
    parser.add_argument("--registry", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument(
        "--approve-training-licence",
        action="append",
        default=[],
        help="Exact row-level licence string explicitly approved after review; repeatable",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        count, snapshot_path, manifest_path = import_registered_wfd_release(
            args.input,
            args.expected_sha256,
            args.registry,
            args.output,
            retrieved_at_utc=datetime.now(timezone.utc),
            approved_training_licences=tuple(args.approve_training_licence),
        )
    except (OSError, RuntimeError, ValueError) as exc:
        print(f"WFD import failed: {exc}", file=sys.stderr)
        return 2
    print(f"Imported {count} WFD records into canonical v2.")
    print(f"Canonical snapshot: {snapshot_path}")
    print(f"Release manifest: {manifest_path}")
    print("Date-only records remain excluded from kickoff-ordered feature training.")
    print("Only explicitly approved row-level licences are marked training-eligible.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

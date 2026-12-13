"""Audit canonical fixtures, result-availability evidence and score snapshots."""
from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path

from omegaplus_engine.data.availability import read_availability_ledger
from omegaplus_engine.data.result_versions import (
    audit_result_version_bundle,
    read_result_versions,
)
from omegaplus_engine.data.schema_v2 import read_v2_snapshot


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="omegaplus-audit-result-versions",
        description="Require exact joins across canonical fixtures, availability evidence and score versions.",
    )
    parser.add_argument("--matches", required=True, help="Canonical match v2 CSV")
    parser.add_argument("--availability", required=True, help="Result availability ledger CSV")
    parser.add_argument("--scores", required=True, help="Immutable result-version score CSV")
    parser.add_argument("--output", required=True, help="JSON audit report destination")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        matches = read_v2_snapshot(args.matches)
        availability = read_availability_ledger(args.availability)
        scores = read_result_versions(args.scores)
        audit = audit_result_version_bundle(matches, availability, scores)
        destination = Path(args.output)
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(
            json.dumps(asdict(audit) | {"complete": audit.complete}, indent=2) + "\\n",
            encoding="utf-8",
        )
    except (OSError, ValueError) as exc:
        print(f"Result-version audit failed: {exc}", file=sys.stderr)
        return 2

    print(f"Audited {audit.availability_version_count} availability versions.")
    print(f"Score snapshots: {audit.score_snapshot_count}")
    print(f"SHA-256: {audit.score_snapshot_sha256}")
    print(f"Report: {destination}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

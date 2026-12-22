#!/usr/bin/env python3
"""Create, verify, export, or compare tamper-evident ledger checkpoints."""
from __future__ import annotations

import argparse
from datetime import datetime
import json
from pathlib import Path
import sqlite3

from omegaplus_engine.data.observation_ledger_checkpoints import (
    create_observation_ledger_checkpoint,
    export_observation_ledger_anchor,
    verify_external_observation_ledger_anchor,
    verify_observation_ledger_checkpoints,
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", required=True, type=Path, help="SQLite ledger database")
    actions = parser.add_mutually_exclusive_group()
    actions.add_argument(
        "--create", action="store_true",
        help="append a checkpoint; default behavior verifies existing checkpoints",
    )
    actions.add_argument(
        "--export-anchor", type=Path,
        help="write the latest clean checkpoint to an external JSON manifest",
    )
    actions.add_argument(
        "--verify-anchor", type=Path,
        help="compare an external JSON anchor with the current ledger",
    )
    parser.add_argument(
        "--created-at-utc",
        help="optional timezone-aware ISO-8601 timestamp for reproducible checkpoint creation",
    )
    args = parser.parse_args()
    try:
        if args.export_anchor is not None:
            if args.created_at_utc is not None:
                raise ValueError("--created-at-utc requires --create")
            result = export_observation_ledger_anchor(args.database, args.export_anchor)
        elif args.verify_anchor is not None:
            if args.created_at_utc is not None:
                raise ValueError("--created-at-utc requires --create")
            result = verify_external_observation_ledger_anchor(args.database, args.verify_anchor)
        elif args.create:
            if args.created_at_utc is None:
                result = create_observation_ledger_checkpoint(args.database)
            else:
                timestamp = datetime.fromisoformat(args.created_at_utc.replace("Z", "+00:00"))
                if timestamp.tzinfo is None or timestamp.utcoffset() is None:
                    raise ValueError("--created-at-utc must include a timezone")
                result = create_observation_ledger_checkpoint(
                    args.database, created_at_utc=timestamp
                )
        else:
            if args.created_at_utc is not None:
                raise ValueError("--created-at-utc requires --create")
            result = verify_observation_ledger_checkpoints(args.database)
    except (OSError, sqlite3.Error, ValueError) as exc:
        print(json.dumps({"status": "error", "error": str(exc)}, sort_keys=True, indent=2))
        return 2

    print(json.dumps(result, sort_keys=True, indent=2))
    if result["status"] in {"clean", "checkpoint_created", "anchor_exported"}:
        return 0
    if result["status"] in {"tampered", "external_anchor_mismatch"}:
        return 2
    return 1


if __name__ == "__main__":
    raise SystemExit(main())

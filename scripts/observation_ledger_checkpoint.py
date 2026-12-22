#!/usr/bin/env python3
"""Create or verify tamper-evident checkpoints for a provider observation ledger."""
from __future__ import annotations

import argparse
from datetime import datetime
import json
from pathlib import Path
import sqlite3

from omegaplus_engine.data.observation_ledger_checkpoints import (
    create_observation_ledger_checkpoint,
    verify_observation_ledger_checkpoints,
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", required=True, type=Path, help="SQLite ledger database")
    parser.add_argument(
        "--create", action="store_true",
        help="append a checkpoint; default behavior verifies existing checkpoints",
    )
    parser.add_argument(
        "--created-at-utc",
        help="optional timezone-aware ISO-8601 timestamp for reproducible checkpoint creation",
    )
    args = parser.parse_args()
    try:
        if args.create:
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
    if result["status"] in {"clean", "checkpoint_created"}:
        return 0
    if result["status"] == "tampered":
        return 2
    return 1


if __name__ == "__main__":
    raise SystemExit(main())

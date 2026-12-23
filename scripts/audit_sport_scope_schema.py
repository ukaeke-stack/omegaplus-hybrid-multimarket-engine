"""CLI entry point for the read-only sport-scope schema audit."""
from __future__ import annotations

import argparse
from contextlib import closing
import json
import sqlite3
from pathlib import Path

from omegaplus_engine.data.sport_scope_audit import audit_sport_scope


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path, help="Existing SQLite database path")
    parser.add_argument(
        "--strict", action="store_true",
        help="Exit non-zero for legacy, incomplete, or football-default domain scope",
    )
    args = parser.parse_args()
    if not args.database.is_file():
        parser.error(f"database does not exist: {args.database}")
    # as_uri() percent-encodes URI-reserved characters in valid filesystem paths.
    database_uri = args.database.resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(database_uri, uri=True)) as connection:
        report = audit_sport_scope(connection)
    print(json.dumps(report, indent=2, sort_keys=True))
    unsafe_scope = any((
        report["legacy_unscoped_tables"],
        report["incomplete_sport_scope_tables"],
        report["football_default_tables"],
    ))
    return 1 if args.strict and unsafe_scope else 0


if __name__ == "__main__":
    raise SystemExit(main())

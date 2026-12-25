#!/usr/bin/env python3
"""Audit persisted provider authorization metadata in OMEGAPLUS SQLite stores."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sqlite3

from omegaplus_engine.data.authorization_provenance_database import audit_database


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--database", action="append", required=True, type=Path,
        help="SQLite database path; repeat to audit multiple databases",
    )
    args = parser.parse_args()
    results = []
    failed = False
    for path in args.database:
        try:
            result = audit_database(path)
        except (OSError, sqlite3.Error, ValueError) as exc:
            result = {"database": path.name, "status": "error", "error": str(exc)}
        results.append(result)
        failed = failed or result["status"] != "clean"
    print(json.dumps({
        "schema": "omegaplus-authorization-provenance-audit-v1",
        "databases_audited": len(results),
        "status": "review_required" if failed else "clean",
        "results": results,
        "legal_rights_verified": False,
    }, sort_keys=True, indent=2))
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())

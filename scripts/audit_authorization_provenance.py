#!/usr/bin/env python3
"""Audit persisted provider authorization metadata in OMEGAPLUS SQLite stores."""
from __future__ import annotations

import argparse
import json
import sqlite3
from pathlib import Path
from typing import Any

from omegaplus_engine.data.authorization_provenance_audit import audit_authorization_provenance

_TABLES = (
    "match_observations",
    "fixture_observations",
    "fixture_statistics_observations",
)


def audit_database(path: Path) -> dict[str, Any]:
    if not path.is_file():
        raise FileNotFoundError(f"database file does not exist: {path}")
    connection = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    try:
        present = {
            row["name"]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        stores: dict[str, Any] = {}
        for table in _TABLES:
            if table not in present:
                stores[table] = {"status": "not_present"}
                continue
            rows = connection.execute(f'SELECT * FROM "{table}"').fetchall()
            stores[table] = audit_authorization_provenance(dict(row) for row in rows)
        audited_tables = [name for name, result in stores.items() if result["status"] != "not_present"]
        if not audited_tables:
            status = "no_supported_observation_tables"
        elif any(stores[name]["status"] != "clean" for name in audited_tables):
            status = "review_required"
        else:
            status = "clean"
        return {
            "database": path.name,
            "status": status,
            "stores_audited": len(audited_tables),
            "stores": stores,
            "legal_rights_verified": False,
        }
    finally:
        connection.close()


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

"""Read-only audit of sport scoping across an existing SQLite database."""
from __future__ import annotations

import sqlite3
from typing import Any

from omegaplus_engine.sports.catalog import SPORTS

_SCOPE_TERMS = (
    "match", "fixture", "competition", "team", "player", "settlement",
    "prediction", "odds", "market", "event", "participant", "season",
    "venue", "result", "identity", "mapping", "lineup", "statistic",
)


def audit_sport_scope(connection: sqlite3.Connection) -> dict[str, Any]:
    """Inspect user tables and classify explicit, incomplete and invalid sport scope.

    The audit does not change database contents or connection configuration.
    """
    known_sport_ids = tuple(item.sport_id for item in SPORTS.list())
    tables = connection.execute(
        "SELECT name FROM sqlite_master WHERE type='table' "
        "AND name NOT LIKE 'sqlite_%' ORDER BY name"
    ).fetchall()
    records = []
    for (raw_name,) in tables:
        name = str(raw_name)
        quoted = '"' + name.replace('"', '""') + '"'
        columns = connection.execute(f"PRAGMA table_info({quoted})").fetchall()
        sport_column = next((row for row in columns if row[1] == "sport_id"), None)
        relevant = any(term in name.casefold() for term in _SCOPE_TERMS)
        null_sport_rows = None
        invalid_sport_ids: list[str] = []
        default = None
        nullable = None
        if sport_column is not None:
            nullable = not bool(sport_column[3])
            default = sport_column[4]
            null_sport_rows = int(connection.execute(
                f"SELECT COUNT(*) FROM {quoted} WHERE sport_id IS NULL "
                "OR TRIM(CAST(sport_id AS TEXT)) = ''"
            ).fetchone()[0])
            if known_sport_ids:
                placeholders = ", ".join("?" for _ in known_sport_ids)
                invalid_sport_ids = [
                    str(row[0]) for row in connection.execute(
                        f"SELECT DISTINCT CAST(sport_id AS TEXT) FROM {quoted} "
                        f"WHERE sport_id IS NOT NULL "
                        f"AND TRIM(CAST(sport_id AS TEXT)) <> '' "
                        f"AND CAST(sport_id AS TEXT) NOT IN ({placeholders}) "
                        "ORDER BY CAST(sport_id AS TEXT)",
                        known_sport_ids,
                    ).fetchall()
                ]
            default_value = str(default).strip("'\\\"") if default is not None else None
            if nullable or null_sport_rows or invalid_sport_ids:
                status = "sport_scoped_incomplete"
            elif default_value == "football":
                status = "sport_scoped_with_football_default"
            else:
                status = "sport_scoped"
        elif relevant:
            status = "legacy_unscoped"
        else:
            status = "not_sport_scoped_domain"
        records.append({
            "table": name,
            "status": status,
            "sport_id_present": sport_column is not None,
            "sport_id_nullable": nullable,
            "sport_id_default": default,
            "null_or_blank_sport_id_rows": null_sport_rows,
            "invalid_sport_ids": invalid_sport_ids,
            "columns": [str(row[1]) for row in columns],
        })
    statuses = (
        "sport_scoped", "sport_scoped_with_football_default",
        "sport_scoped_incomplete", "legacy_unscoped",
        "not_sport_scoped_domain",
    )
    counts = {
        status: sum(1 for row in records if row["status"] == status)
        for status in statuses
    }
    return {
        "schema_version": 3,
        "table_count": len(records),
        "counts": counts,
        "known_sport_ids": list(known_sport_ids),
        "legacy_unscoped_tables": [
            row["table"] for row in records if row["status"] == "legacy_unscoped"
        ],
        "football_default_tables": [
            row["table"] for row in records
            if row["status"] == "sport_scoped_with_football_default"
        ],
        "incomplete_sport_scope_tables": [
            row["table"] for row in records
            if row["status"] == "sport_scoped_incomplete"
        ],
        "tables": records,
        "migration_policy": (
            "Read-only audit. Never infer sport_id for legacy, null or unknown rows; "
            "require source-backed evidence or explicit reviewer-approved migration."
        ),
    }

"""Read-only audit of sport scoping across an existing SQLite database."""
from __future__ import annotations

import sqlite3
from typing import Any

_SCOPE_TERMS = (
    "match", "fixture", "competition", "team", "player", "settlement",
    "prediction", "odds", "market", "event", "participant", "season",
    "venue", "result", "identity", "mapping", "lineup", "statistic",
)


def audit_sport_scope(connection: sqlite3.Connection) -> dict[str, Any]:
    """Inspect user tables and classify explicit and incomplete sport scope."""
    connection.row_factory = sqlite3.Row
    tables = connection.execute(
        "SELECT name FROM sqlite_master WHERE type='table' "
        "AND name NOT LIKE 'sqlite_%' ORDER BY name"
    ).fetchall()
    records = []
    for table in tables:
        name = str(table["name"])
        quoted = '"' + name.replace('"', '""') + '"'
        columns = connection.execute(f"PRAGMA table_info({quoted})").fetchall()
        names = [str(row["name"]) for row in columns]
        sport_column = next((row for row in columns if row["name"] == "sport_id"), None)
        relevant = any(term in name.casefold() for term in _SCOPE_TERMS)
        null_sport_rows = None
        default = None
        nullable = None
        if sport_column is not None:
            nullable = not bool(sport_column["notnull"])
            default = sport_column["dflt_value"]
            null_sport_rows = int(connection.execute(
                f"SELECT COUNT(*) FROM {quoted} WHERE sport_id IS NULL "
                "OR TRIM(CAST(sport_id AS TEXT)) = ''"
            ).fetchone()[0])
            default_value = str(default).strip("'\\\"") if default is not None else None
            if nullable or null_sport_rows:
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
            "columns": names,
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
        "schema_version": 2,
        "table_count": len(records),
        "counts": counts,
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
            "Read-only audit. Never infer sport_id for legacy or null rows; require "
            "source-backed evidence or explicit reviewer-approved migration."
        ),
    }

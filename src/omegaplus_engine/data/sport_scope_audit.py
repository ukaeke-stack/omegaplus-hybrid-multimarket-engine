"""Read-only audit of sport scoping across an existing SQLite database."""
from __future__ import annotations

import sqlite3
from typing import Any

_SCOPE_TERMS = (
    "match", "fixture", "competition", "team", "player", "settlement",
    "prediction", "odds", "market", "event", "participant", "season", "venue", "result",
)


def audit_sport_scope(connection: sqlite3.Connection) -> dict[str, Any]:
    """Inspect user tables and classify whether sport_id is explicitly stored."""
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
        scoped = "sport_id" in names
        relevant = any(term in name.casefold() for term in _SCOPE_TERMS)
        if scoped:
            defaults = {
                str(row["dflt_value"]).strip("'\\\"")
                for row in columns
                if row["name"] == "sport_id" and row["dflt_value"] is not None
            }
            status = (
                "sport_scoped_with_football_default"
                if "football" in defaults else "sport_scoped"
            )
        elif relevant:
            status = "legacy_unscoped"
        else:
            status = "not_sport_scoped_domain"
        records.append({
            "table": name, "status": status,
            "sport_id_present": scoped, "columns": names,
        })
    statuses = (
        "sport_scoped", "sport_scoped_with_football_default",
        "legacy_unscoped", "not_sport_scoped_domain",
    )
    counts = {
        status: sum(1 for row in records if row["status"] == status)
        for status in statuses
    }
    return {
        "schema_version": 1,
        "table_count": len(records),
        "counts": counts,
        "legacy_unscoped_tables": [
            row["table"] for row in records if row["status"] == "legacy_unscoped"
        ],
        "football_default_tables": [
            row["table"] for row in records
            if row["status"] == "sport_scoped_with_football_default"
        ],
        "tables": records,
        "migration_policy": (
            "Read-only audit. Never infer sport_id for legacy rows; require "
            "source-backed evidence or explicit reviewer-approved migration."
        ),
    }

"""Read-only SQLite database wrapper for authorization provenance audits."""
from __future__ import annotations

from pathlib import Path
import sqlite3
from typing import Any

from omegaplus_engine.data.authorization_provenance_audit import audit_authorization_provenance
from omegaplus_engine.data.observation_ledger_checkpoints import verify_observation_ledger_checkpoints

_TABLES = (
    "match_observations",
    "fixture_observations",
    "fixture_statistics_observations",
    "provider_observations",
)


def audit_database(path: Path) -> dict[str, Any]:
    """Audit supported observation tables without modifying the database."""
    path = Path(path)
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
            def normalized_rows():
                for stored in rows:
                    item = dict(stored)
                    # The append-only capture ledger names this field source_name;
                    # the three normalized observation stores use source.
                    if table == "provider_observations":
                        item["source"] = item.get("source_name")
                    yield item
            stores[table] = audit_authorization_provenance(normalized_rows())
        checkpoint_audit = verify_observation_ledger_checkpoints(path)
        audited_tables = [name for name, result in stores.items() if result["status"] != "not_present"]
        if not audited_tables:
            status = "no_supported_observation_tables"
        elif (
            any(stores[name]["status"] != "clean" for name in audited_tables)
            or checkpoint_audit["status"] in {"tampered", "checkpoint_stale"}
            or (
                checkpoint_audit["status"] == "no_checkpoints"
                and checkpoint_audit.get("rows_verified", 0) > 0
            )
        ):
            status = "review_required"
        else:
            status = "clean"
        return {
            "database": path.name,
            "status": status,
            "stores_audited": len(audited_tables),
            "stores": stores,
            "observation_ledger_checkpoints": checkpoint_audit,
            "legal_rights_verified": False,
        }
    finally:
        connection.close()

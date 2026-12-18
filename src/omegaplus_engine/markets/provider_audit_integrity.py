"""Human-anchored integrity checkpoints for append-only provider audit ledgers.

This detects edits/deletions/reordering of rows covered by a checkpoint. It is
not a remote signature or protection against an attacker who can rewrite both
the database and its checkpoint history.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
from contextlib import closing
from datetime import datetime, timezone


_AUDIT_TABLES = (
    "provider_discovery_sightings",
    "provider_discovery_failures",
    "provider_identity_review_events",
    "provider_evidence_checks",
    "provider_evidence_baselines",
    "provider_evidence_verification_events",
    "provider_evidence_retry_events",
    "provider_evidence_retry_lease_events",
    "provider_review_events",
)


def _utc(value: datetime) -> str:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("checkpoint timestamp must be timezone-aware")
    return value.astimezone(timezone.utc).isoformat()


def _ensure_checkpoint_table(db: sqlite3.Connection) -> None:
    db.execute("""
        CREATE TABLE IF NOT EXISTS provider_audit_integrity_checkpoints (
            checkpoint_id INTEGER PRIMARY KEY AUTOINCREMENT,
            reviewer_id TEXT NOT NULL,
            reason TEXT NOT NULL,
            created_at_utc TEXT NOT NULL,
            ledger_manifest_json TEXT NOT NULL
        )
    """)
    db.execute("""
        CREATE TRIGGER IF NOT EXISTS provider_audit_integrity_checkpoints_no_update
        BEFORE UPDATE ON provider_audit_integrity_checkpoints
        BEGIN SELECT RAISE(ABORT, 'integrity checkpoint history is append-only'); END
    """)
    db.execute("""
        CREATE TRIGGER IF NOT EXISTS provider_audit_integrity_checkpoints_no_delete
        BEFORE DELETE ON provider_audit_integrity_checkpoints
        BEGIN SELECT RAISE(ABORT, 'integrity checkpoint history is append-only'); END
    """)


def _manifest(db: sqlite3.Connection) -> dict:
    result = {}
    for table in _AUDIT_TABLES:
        columns = db.execute(f"PRAGMA table_info({table})").fetchall()
        if not columns:
            raise RuntimeError(f"required audit ledger table is missing: {table}")
        primary_keys = sorted(
            (row["pk"], row["name"]) for row in columns if row["pk"]
        )
        if not primary_keys:
            raise RuntimeError(f"audit ledger table has no primary key: {table}")
        order = ", ".join(name for _, name in primary_keys)
        rows = db.execute(f"SELECT * FROM {table} ORDER BY {order}").fetchall()
        count = len(rows)
        canonical = json.dumps(
            [dict(row) for row in rows],
            sort_keys=True, separators=(",", ":"), ensure_ascii=False,
        ).encode("utf-8")
        result[table] = {
            "row_count": count,
            "sha256": hashlib.sha256(canonical).hexdigest(),
        }
    return result


def create_provider_audit_integrity_checkpoint(
    registry,
    *,
    reviewer_id: str,
    reason: str,
    created_at_utc: datetime,
) -> int:
    """Append an explicitly human-attributed checkpoint; never alter source rows."""
    if not isinstance(reviewer_id, str) or not reviewer_id.strip():
        raise ValueError("reviewer identity is required")
    if reviewer_id.strip().lower().startswith(("automated", "system", "bot")):
        raise ValueError("checkpoint requires a human reviewer identity")
    if not isinstance(reason, str) or not reason.strip():
        raise ValueError("checkpoint reason is required")
    timestamp = _utc(created_at_utc)
    with closing(registry._connect()) as db:
        db.execute("BEGIN IMMEDIATE")
        _ensure_checkpoint_table(db)
        manifest = _manifest(db)
        cursor = db.execute(
            """INSERT INTO provider_audit_integrity_checkpoints
               (reviewer_id,reason,created_at_utc,ledger_manifest_json)
               VALUES(?,?,?,?)""",
            (reviewer_id.strip(), reason.strip(), timestamp,
             json.dumps(manifest, sort_keys=True, separators=(",", ":"))),
        )
        db.commit()
        return int(cursor.lastrowid)


def verify_provider_audit_integrity(registry) -> dict:
    """Verify the latest checkpoint's exact row prefixes without changing the DB."""
    with closing(registry._connect()) as db:
        db.execute("BEGIN")
        exists = db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
            ("provider_audit_integrity_checkpoints",),
        ).fetchone()
        if exists is None:
            db.rollback()
            return {"status": "unanchored", "checkpoint_id": None,
                    "tables": {}, "message": "No human-approved integrity checkpoint exists."}
        row = db.execute(
            """SELECT * FROM provider_audit_integrity_checkpoints
               ORDER BY checkpoint_id DESC LIMIT 1"""
        ).fetchone()
        if row is None:
            db.rollback()
            return {"status": "unanchored", "checkpoint_id": None,
                    "tables": {}, "message": "No human-approved integrity checkpoint exists."}
        try:
            anchored = json.loads(row["ledger_manifest_json"])
            if not isinstance(anchored, dict) or set(anchored) != set(_AUDIT_TABLES):
                raise ValueError("checkpoint manifest table set is invalid")
        except (TypeError, ValueError, json.JSONDecodeError):
            db.rollback()
            return {"status": "tampered", "checkpoint_id": row["checkpoint_id"],
                    "tables": {}, "message": "Checkpoint manifest is malformed."}

        current = _manifest(db)
        table_results = {}
        tampered = False
        additions = False
        for table in _AUDIT_TABLES:
            expected = anchored[table]
            if not isinstance(expected, dict):
                expected = {}
            expected_count = expected.get("row_count")
            expected_hash = expected.get("sha256")
            actual_count = current[table]["row_count"]
            if (isinstance(expected_count, bool) or not isinstance(expected_count, int)
                    or expected_count < 0 or not isinstance(expected_hash, str)
                    or len(expected_hash) != 64):
                state = "invalid_checkpoint"
                tampered = True
            elif actual_count < expected_count:
                state = "rows_missing"
                tampered = True
            else:
                prefix_rows = db.execute(
                    f"SELECT * FROM {table} ORDER BY " +
                    ", ".join(name for _, name in sorted(
                        (col["pk"], col["name"]) for col in
                        db.execute(f"PRAGMA table_info({table})").fetchall() if col["pk"]
                    )) + " LIMIT ?",
                    (expected_count,),
                ).fetchall()
                prefix = json.dumps(
                    [dict(item) for item in prefix_rows],
                    sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                ).encode("utf-8")
                prefix_hash = hashlib.sha256(prefix).hexdigest()
                if prefix_hash != expected_hash:
                    state = "content_mismatch"
                    tampered = True
                elif actual_count > expected_count:
                    state = "new_rows_since_checkpoint"
                    additions = True
                else:
                    state = "verified"
            table_results[table] = {
                "status": state,
                "checkpoint_rows": expected_count,
                "current_rows": actual_count,
            }
        db.rollback()
    status = "tampered" if tampered else "new_events" if additions else "verified"
    return {
        "status": status,
        "checkpoint_id": row["checkpoint_id"],
        "reviewer_id": row["reviewer_id"],
        "created_at_utc": row["created_at_utc"],
        "tables": table_results,
        "message": (
            "Checkpointed audit rows match." if status == "verified"
            else "New audit rows exist after the checkpoint; create a new reviewed checkpoint."
            if status == "new_events"
            else "At least one checkpointed audit ledger differs from its anchored prefix."
        ),
    }

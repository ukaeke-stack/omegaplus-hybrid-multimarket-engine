"""Tamper-evident checkpoints for the prospective provider observation ledger.

Checkpoints detect changes to rows made after a checkpoint using a deterministic
hash chain. The checkpoint records are themselves append-only under normal SQL
access. Because both data and checkpoints live in the same SQLite file, this is
not protection against an attacker who can rewrite the entire database file or
replace every checkpoint; export checkpoint digests to an independently
controlled system for that stronger threat model.
"""
from __future__ import annotations

import base64
from contextlib import closing
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sqlite3
from typing import Any


_CHECKPOINT_SCHEMA = """
CREATE TABLE IF NOT EXISTS provider_observation_checkpoints (
    checkpoint_id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at_utc TEXT NOT NULL,
    row_count INTEGER NOT NULL CHECK(row_count > 0),
    last_observation_id INTEGER NOT NULL CHECK(last_observation_id > 0),
    ledger_chain_sha256 TEXT NOT NULL,
    previous_checkpoint_sha256 TEXT,
    checkpoint_sha256 TEXT NOT NULL UNIQUE
);
CREATE TRIGGER IF NOT EXISTS provider_observation_checkpoints_no_update
BEFORE UPDATE ON provider_observation_checkpoints
BEGIN
    SELECT RAISE(ABORT, 'observation checkpoints are append-only');
END;
CREATE TRIGGER IF NOT EXISTS provider_observation_checkpoints_no_delete
BEFORE DELETE ON provider_observation_checkpoints
BEGIN
    SELECT RAISE(ABORT, 'observation checkpoints are append-only');
END;
"""

_INITIAL_CHAIN = hashlib.sha256(b"omegaplus-provider-observation-ledger-v1").hexdigest()


def _canonical_row(row: sqlite3.Row) -> bytes:
    value: dict[str, Any] = dict(row)
    payload = value.get("raw_payload")
    if payload is not None:
        value["raw_payload"] = {
            "base64": base64.b64encode(bytes(payload)).decode("ascii")
        }
    encoded = json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
        allow_nan=False,
    )
    return encoded.encode("utf-8")


def _advance_chain(previous: str, row: sqlite3.Row) -> str:
    digest = hashlib.sha256()
    digest.update(bytes.fromhex(previous))
    digest.update(b"\\n")
    digest.update(_canonical_row(row))
    return digest.hexdigest()


def _checkpoint_digest(
    *,
    checkpoint_id: int,
    created_at_utc: str,
    row_count: int,
    last_observation_id: int,
    ledger_chain_sha256: str,
    previous_checkpoint_sha256: str | None,
) -> str:
    payload = {
        "checkpoint_id": checkpoint_id,
        "created_at_utc": created_at_utc,
        "row_count": row_count,
        "last_observation_id": last_observation_id,
        "ledger_chain_sha256": ledger_chain_sha256,
        "previous_checkpoint_sha256": previous_checkpoint_sha256,
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _connect(database: str | Path, *, read_only: bool = False) -> sqlite3.Connection:
    if read_only:
        uri = Path(database).resolve().as_uri() + "?mode=ro"
        connection = sqlite3.connect(uri, uri=True, isolation_level=None)
    else:
        connection = sqlite3.connect(str(database), isolation_level=None)
    connection.row_factory = sqlite3.Row
    return connection


def create_observation_ledger_checkpoint(
    database: str | Path, *, created_at_utc: datetime | None = None
) -> dict[str, Any]:
    """Append a checkpoint for all current ledger rows in one transaction."""
    database_path = Path(database)
    if not database_path.is_file():
        raise FileNotFoundError(f"observation ledger database does not exist: {database_path}")
    timestamp = created_at_utc or datetime.now(timezone.utc)
    if not isinstance(timestamp, datetime) or timestamp.tzinfo is None or timestamp.utcoffset() is None:
        raise ValueError("created_at_utc must be a timezone-aware datetime")
    created = timestamp.astimezone(timezone.utc).isoformat()
    with closing(_connect(database)) as connection:
        connection.executescript(_CHECKPOINT_SCHEMA)
        connection.execute("BEGIN IMMEDIATE")
        try:
            integrity = _verify_connection(connection)
            if integrity["status"] == "tampered":
                raise ValueError("cannot create a checkpoint while existing ledger checkpoints are invalid")
            if connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='provider_observations'"
            ).fetchone() is None:
                raise ValueError("provider_observations table does not exist")
            previous = connection.execute(
                "SELECT * FROM provider_observation_checkpoints ORDER BY checkpoint_id DESC LIMIT 1"
            ).fetchone()
            prior_id = int(previous["last_observation_id"]) if previous else 0
            rows = connection.execute(
                "SELECT * FROM provider_observations ORDER BY observation_id"
            ).fetchall()
            if not rows:
                raise ValueError("cannot checkpoint an empty observation ledger")
            chain = _INITIAL_CHAIN
            for row in rows:
                chain = _advance_chain(chain, row)
            row_count = len(rows)
            last_id = int(rows[-1]["observation_id"])
            if previous is not None and last_id <= prior_id:
                raise ValueError("ledger has no new observations since the latest checkpoint")
            checkpoint_id = (
                int(connection.execute(
                    "SELECT COALESCE(MAX(checkpoint_id), 0) + 1 FROM provider_observation_checkpoints"
                ).fetchone()[0])
            )
            previous_digest = previous["checkpoint_sha256"] if previous else None
            checkpoint_hash = _checkpoint_digest(
                checkpoint_id=checkpoint_id,
                created_at_utc=created,
                row_count=row_count,
                last_observation_id=last_id,
                ledger_chain_sha256=chain,
                previous_checkpoint_sha256=previous_digest,
            )
            connection.execute(
                """INSERT INTO provider_observation_checkpoints
                (checkpoint_id, created_at_utc, row_count, last_observation_id,
                 ledger_chain_sha256, previous_checkpoint_sha256, checkpoint_sha256)
                VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (checkpoint_id, created, row_count, last_id, chain, previous_digest, checkpoint_hash),
            )
            connection.execute("COMMIT")
            return {
                "status": "checkpoint_created",
                "checkpoint_id": checkpoint_id,
                "row_count": row_count,
                "last_observation_id": last_id,
                "ledger_chain_sha256": chain,
                "checkpoint_sha256": checkpoint_hash,
            }
        except Exception:
            connection.execute("ROLLBACK")
            raise


def _verify_connection(connection: sqlite3.Connection) -> dict[str, Any]:
    tables = {
        row["name"] for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()
    }
    if "provider_observations" not in tables:
        return {"status": "missing_ledger", "checkpoints_verified": 0, "rows_verified": 0}
    if "provider_observation_checkpoints" not in tables:
        row_count = int(connection.execute(
            "SELECT COUNT(*) FROM provider_observations"
        ).fetchone()[0])
        return {
            "status": "no_checkpoints",
            "checkpoints_verified": 0,
            "rows_verified": row_count,
        }
    checkpoints = connection.execute(
        "SELECT * FROM provider_observation_checkpoints ORDER BY checkpoint_id"
    ).fetchall()
    rows = connection.execute(
        "SELECT * FROM provider_observations ORDER BY observation_id"
    ).fetchall()
    if not checkpoints:
        return {
            "status": "no_checkpoints",
            "checkpoints_verified": 0,
            "rows_verified": len(rows),
        }

    chain = _INITIAL_CHAIN
    row_index = 0
    previous_digest = None
    findings: list[dict[str, Any]] = []
    for expected_id, checkpoint in enumerate(checkpoints, start=1):
        checkpoint_id = int(checkpoint["checkpoint_id"])
        if checkpoint_id != expected_id:
            findings.append({"checkpoint_id": checkpoint_id, "reason": "checkpoint_id_sequence_gap"})
            break
        boundary_count = int(checkpoint["row_count"])
        boundary_last_id = int(checkpoint["last_observation_id"])
        while row_index < len(rows) and int(rows[row_index]["observation_id"]) <= boundary_last_id:
            chain = _advance_chain(chain, rows[row_index])
            row_index += 1
        if row_index != boundary_count:
            findings.append({"checkpoint_id": checkpoint_id, "reason": "checkpoint_row_count_mismatch"})
            break
        actual_last_id = int(rows[row_index - 1]["observation_id"]) if row_index else 0
        if actual_last_id != boundary_last_id:
            findings.append({"checkpoint_id": checkpoint_id, "reason": "checkpoint_last_observation_mismatch"})
            break
        if chain != checkpoint["ledger_chain_sha256"]:
            findings.append({"checkpoint_id": checkpoint_id, "reason": "ledger_chain_digest_mismatch"})
            break
        if checkpoint["previous_checkpoint_sha256"] != previous_digest:
            findings.append({"checkpoint_id": checkpoint_id, "reason": "checkpoint_link_mismatch"})
            break
        expected_hash = _checkpoint_digest(
            checkpoint_id=checkpoint_id,
            created_at_utc=checkpoint["created_at_utc"],
            row_count=boundary_count,
            last_observation_id=boundary_last_id,
            ledger_chain_sha256=checkpoint["ledger_chain_sha256"],
            previous_checkpoint_sha256=checkpoint["previous_checkpoint_sha256"],
        )
        if expected_hash != checkpoint["checkpoint_sha256"]:
            findings.append({"checkpoint_id": checkpoint_id, "reason": "checkpoint_digest_mismatch"})
            break
        previous_digest = checkpoint["checkpoint_sha256"]

    verified = len(checkpoints) - len(findings)
    last_checkpoint_count = int(checkpoints[-1]["row_count"])
    uncheckpointed_rows = max(0, len(rows) - last_checkpoint_count)
    status = (
        "tampered" if findings
        else "checkpoint_stale" if uncheckpointed_rows
        else "clean"
    )
    return {
        "status": status,
        "checkpoints_verified": verified,
        "rows_verified": int(checkpoints[verified - 1]["row_count"]) if verified else 0,
        "uncheckpointed_rows": uncheckpointed_rows,
        "findings": findings,
        "external_anchor_required_for_database_rewrite_resistance": True,
    }


def verify_observation_ledger_checkpoints(database: str | Path) -> dict[str, Any]:
    """Verify ledger rows and every stored checkpoint, including checkpoint links."""
    database_path = Path(database)
    if not database_path.is_file():
        raise FileNotFoundError(f"observation ledger database does not exist: {database_path}")
    with closing(_connect(database_path, read_only=True)) as connection:
        return _verify_connection(connection)


_EXTERNAL_MANIFEST_SCHEMA = "omegaplus-observation-ledger-anchor-v1"


def export_observation_ledger_anchor(
    database: str | Path, destination: str | Path
) -> dict[str, Any]:
    """Export the latest clean checkpoint as a portable external trust anchor."""
    import os
    import tempfile

    database_path = Path(database).resolve()
    destination_path = Path(destination).resolve()
    if destination_path == database_path:
        raise ValueError("external anchor destination must not overwrite the ledger database")
    report = verify_observation_ledger_checkpoints(database_path)
    if report["status"] != "clean":
        raise ValueError(
            "external anchor export requires a clean ledger; "
            f"current status is {report['status']}"
        )
    with closing(_connect(database_path, read_only=True)) as connection:
        row = connection.execute(
            "SELECT * FROM provider_observation_checkpoints "
            "ORDER BY checkpoint_id DESC LIMIT 1"
        ).fetchone()
    if row is None:
        raise ValueError("no checkpoint exists to export")
    manifest = {
        "schema": _EXTERNAL_MANIFEST_SCHEMA,
        "checkpoint_id": int(row["checkpoint_id"]),
        "created_at_utc": row["created_at_utc"],
        "row_count": int(row["row_count"]),
        "last_observation_id": int(row["last_observation_id"]),
        "ledger_chain_sha256": row["ledger_chain_sha256"],
        "previous_checkpoint_sha256": row["previous_checkpoint_sha256"],
        "checkpoint_sha256": row["checkpoint_sha256"],
    }
    destination_path.parent.mkdir(parents=True, exist_ok=True)
    temporary_name = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=destination_path.parent,
            prefix=f".{destination_path.name}.", suffix=".tmp", delete=False,
        ) as handle:
            temporary_name = handle.name
            json.dump(manifest, handle, sort_keys=True, indent=2, allow_nan=False)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary_name, destination_path)
    finally:
        if temporary_name is not None and os.path.exists(temporary_name):
            os.unlink(temporary_name)
    return {"status": "anchor_exported", "path": str(destination_path), **manifest}


def verify_external_observation_ledger_anchor(
    database: str | Path, manifest_path: str | Path
) -> dict[str, Any]:
    """Compare a portable external anchor with the latest internally verified checkpoint."""
    manifest = json.loads(Path(manifest_path).read_text(encoding="utf-8"))
    if not isinstance(manifest, dict) or manifest.get("schema") != _EXTERNAL_MANIFEST_SCHEMA:
        raise ValueError("unsupported external checkpoint manifest schema")
    required = {
        "checkpoint_id", "created_at_utc", "row_count", "last_observation_id",
        "ledger_chain_sha256", "previous_checkpoint_sha256", "checkpoint_sha256",
    }
    if set(manifest) != required | {"schema"}:
        raise ValueError("external checkpoint manifest has missing or unexpected fields")
    for field in ("checkpoint_id", "row_count", "last_observation_id"):
        value = manifest[field]
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise ValueError(f"external checkpoint manifest field {field} must be a non-negative integer")
    for field in ("ledger_chain_sha256", "checkpoint_sha256"):
        value = manifest[field]
        if not isinstance(value, str) or len(value) != 64 or any(
            character not in "0123456789abcdef" for character in value
        ):
            raise ValueError(f"external checkpoint manifest field {field} must be lowercase SHA-256")
    previous = manifest["previous_checkpoint_sha256"]
    if previous is not None and (
        not isinstance(previous, str) or len(previous) != 64 or any(
            character not in "0123456789abcdef" for character in previous
        )
    ):
        raise ValueError("external checkpoint manifest previous digest must be null or lowercase SHA-256")
    if not isinstance(manifest["created_at_utc"], str) or not manifest["created_at_utc"]:
        raise ValueError("external checkpoint manifest created_at_utc must be a non-empty string")
    report = verify_observation_ledger_checkpoints(database)
    if report["status"] != "clean":
        return {"status": report["status"], "ledger_report": report}
    with closing(_connect(database, read_only=True)) as connection:
        row = connection.execute(
            "SELECT * FROM provider_observation_checkpoints "
            "ORDER BY checkpoint_id DESC LIMIT 1"
        ).fetchone()
    if row is None:
        return {"status": "no_checkpoints"}
    current = {
        "checkpoint_id": int(row["checkpoint_id"]),
        "created_at_utc": row["created_at_utc"],
        "row_count": int(row["row_count"]),
        "last_observation_id": int(row["last_observation_id"]),
        "ledger_chain_sha256": row["ledger_chain_sha256"],
        "previous_checkpoint_sha256": row["previous_checkpoint_sha256"],
        "checkpoint_sha256": row["checkpoint_sha256"],
    }
    matches = all(manifest[key] == value for key, value in current.items())
    return {
        "status": "clean" if matches else "external_anchor_mismatch",
        "anchor_matches": matches,
        "checkpoint_id": current["checkpoint_id"],
        "checkpoint_sha256": current["checkpoint_sha256"],
    }

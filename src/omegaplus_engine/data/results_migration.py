"""Explicit, lossless migration of legacy results evidence into ResultsPageStore.

The source databases are snapshotted through SQLite's backup API. Legacy
canonical observations are copied verbatim into the active canonical table and
also retained in dedicated archive tables. Only results-owned scheduler tables
are copied; provider polling/statistics tables are never modified or imported.
"""
from __future__ import annotations

from contextlib import closing
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sqlite3
import tempfile
from typing import Any

from omegaplus_engine.data.results_page_store import ResultsPageStore


MATCH_TABLES = {
    "match_observations": (
        "observation_id", "match_id", "kickoff_utc", "competition", "home_team",
        "away_team", "home_goals", "away_goals", "source", "retrieved_at_utc",
        "observation_fingerprint", "inserted_at_utc",
    ),
}
SCHEDULER_TABLES = {
    "results_backfill_cursor": (
        "singleton", "start_date", "end_date", "current_date", "current_page",
        "completed", "updated_at",
    ),
    "results_backfill_events": (
        "event_id", "requested_date", "page", "event_type",
        "completed_results_new", "completed_results_reused",
        "non_final_or_unsettled_skipped", "occurred_at",
    ),
}


def _stamp(value: datetime) -> str:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("migration timestamp must be timezone-aware")
    return value.astimezone(timezone.utc).isoformat()


def _connect_readonly(path: Path) -> sqlite3.Connection:
    # URI read-only prevents accidental source writes during inspection.
    db = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True, timeout=15)
    db.row_factory = sqlite3.Row
    return db


def _snapshot(source: Path, target: Path) -> None:
    if not source.is_file() or source.is_symlink():
        raise ValueError(f"source database is missing or is a symlink: {source}")
    src = sqlite3.connect(f"file:{source.resolve().as_posix()}?mode=ro", uri=True, timeout=15)
    dst = sqlite3.connect(str(target), timeout=15)
    try:
        src.backup(dst)
        result = dst.execute("PRAGMA integrity_check").fetchone()[0]
        if result != "ok":
            raise ValueError(f"SQLite snapshot integrity check failed: {result}")
    finally:
        dst.close()
        src.close()


def _schema_and_rows(db: sqlite3.Connection, expected: dict[str, tuple[str, ...]]) -> dict[str, list[dict[str, Any]]]:
    actual_tables = {row["name"] for row in db.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
    )}
    missing = set(expected) - actual_tables
    if missing:
        raise ValueError(f"legacy database is missing required tables: {sorted(missing)}")
    result: dict[str, list[dict[str, Any]]] = {}
    for table, columns in expected.items():
        actual_columns = tuple(row["name"] for row in db.execute(f'PRAGMA table_info("{table}")'))
        if actual_columns != columns:
            raise ValueError(f"unsupported schema for {table}: {actual_columns!r}")
        rows = db.execute(f'SELECT * FROM "{table}" ORDER BY 1').fetchall()
        result[table] = [dict(row) for row in rows]
    return result


def _normalize_schema_sql(value: str | None) -> str:
    """Normalize formatting only; retain identifiers, clauses and constraints."""
    return " ".join((value or "").split()).casefold()


# Exact legacy DDL emitted by the supported CanonicalMatchStore and
# ResultsBackfillCursor implementations. Exact table SQL also pins CHECK and
# PRIMARY KEY constraints, while explicit indexes/triggers are allowlisted below.
EXPECTED_SCHEMA_SQL = {
    "table:match_observations": """CREATE TABLE match_observations (
        observation_id INTEGER PRIMARY KEY AUTOINCREMENT,
        match_id TEXT NOT NULL,
        kickoff_utc TEXT NOT NULL,
        competition TEXT NOT NULL,
        home_team TEXT NOT NULL,
        away_team TEXT NOT NULL,
        home_goals INTEGER NOT NULL CHECK(home_goals >= 0),
        away_goals INTEGER NOT NULL CHECK(away_goals >= 0),
        source TEXT NOT NULL,
        retrieved_at_utc TEXT NOT NULL,
        observation_fingerprint TEXT NOT NULL UNIQUE,
        inserted_at_utc TEXT NOT NULL DEFAULT
            (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
    )""",
    "index:idx_match_observations_match_source": """CREATE INDEX idx_match_observations_match_source
        ON match_observations(match_id, source, retrieved_at_utc)""",
    "trigger:match_observations_no_update": """CREATE TRIGGER match_observations_no_update
        BEFORE UPDATE ON match_observations
        BEGIN SELECT RAISE(ABORT, 'match observations are append-only'); END""",
    "trigger:match_observations_no_delete": """CREATE TRIGGER match_observations_no_delete
        BEFORE DELETE ON match_observations
        BEGIN SELECT RAISE(ABORT, 'match observations are append-only'); END""",
    "table:results_backfill_cursor": """CREATE TABLE results_backfill_cursor (
        singleton INTEGER PRIMARY KEY CHECK(singleton=1),
        start_date TEXT NOT NULL,
        end_date TEXT NOT NULL,
        current_date TEXT NOT NULL,
        current_page INTEGER NOT NULL CHECK(current_page > 0),
        completed INTEGER NOT NULL CHECK(completed IN (0,1)),
        updated_at TEXT NOT NULL
    )""",
    "table:results_backfill_events": """CREATE TABLE results_backfill_events (
        event_id INTEGER PRIMARY KEY AUTOINCREMENT,
        requested_date TEXT NOT NULL,
        page INTEGER NOT NULL,
        event_type TEXT NOT NULL,
        completed_results_new INTEGER NOT NULL,
        completed_results_reused INTEGER NOT NULL,
        non_final_or_unsettled_skipped INTEGER NOT NULL,
        occurred_at TEXT NOT NULL
    )""",
    "trigger:results_backfill_events_no_update": """CREATE TRIGGER results_backfill_events_no_update
        BEFORE UPDATE ON results_backfill_events
        BEGIN SELECT RAISE(ABORT, 'results backfill events are append-only'); END""",
    "trigger:results_backfill_events_no_delete": """CREATE TRIGGER results_backfill_events_no_delete
        BEFORE DELETE ON results_backfill_events
        BEGIN SELECT RAISE(ABORT, 'results backfill events are append-only'); END""",
}


def _validate_schema_contract(
    db: sqlite3.Connection, expected: dict[str, tuple[str, ...]]
) -> None:
    """Reject unknown DDL on results-owned tables; unrelated scheduler objects remain untouched."""
    expected_tables = set(expected)
    actual_objects = db.execute(
        """SELECT type,name,tbl_name,sql FROM sqlite_master
           WHERE (type='table' AND name IN ({tables}))
              OR (type IN ('index','trigger') AND tbl_name IN ({tables}))
           ORDER BY type,name""".format(
               tables=",".join("?" for _ in expected_tables)
           ),
        (*sorted(expected_tables), *sorted(expected_tables)),
    ).fetchall()
    actual: dict[str, str] = {}
    for row in actual_objects:
        if row["sql"] is None:  # SQLite's implicit autoindexes are checked via table SQL.
            continue
        key = f'{row["type"]}:{row["name"]}'
        actual[key] = _normalize_schema_sql(row["sql"])

    allowed = {
        key: _normalize_schema_sql(sql)
        for key, sql in EXPECTED_SCHEMA_SQL.items()
        if key.split(":", 1)[1] in expected_tables
        or (
            key.startswith(("index:", "trigger:"))
            and any(table in sql for table in expected_tables)
        )
    }
    # Match only objects owned by this database's requested results tables.
    allowed = {
        key: value for key, value in allowed.items()
        if key.split(":", 1)[1] in expected_tables
        or any(
            row["tbl_name"] in expected_tables and key == f'{row["type"]}:{row["name"]}'
            for row in actual_objects
        )
    }
    if actual != allowed:
        missing = sorted(set(allowed) - set(actual))
        unexpected = sorted(set(actual) - set(allowed))
        changed = sorted(
            key for key in set(actual) & set(allowed)
            if actual[key] != allowed[key]
        )
        raise ValueError(
            "unsupported legacy results schema contract "
            f"(missing={missing}, unexpected={unexpected}, changed={changed})"
        )
    for table in expected_tables:
        foreign_keys = list(db.execute(f'PRAGMA foreign_key_list("{table}")'))
        if foreign_keys:
            raise ValueError(f"unsupported foreign keys on legacy results table {table}")

def _digest(value: object) -> str:
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                         allow_nan=False)
    return "sha256:" + hashlib.sha256(encoded.encode("utf-8")).hexdigest()

def _schema_manifest(db: sqlite3.Connection, tables: set[str]) -> list[dict[str, object]]:
    """Capture schema SQL and index/FK metadata for results-owned tables."""
    placeholders = ",".join("?" for _ in tables)
    ordered = sorted(tables)
    rows = db.execute(
        """SELECT type,name,tbl_name,sql FROM sqlite_master
           WHERE name IN ({}) OR tbl_name IN ({}) ORDER BY type,name""".format(
               placeholders, placeholders
           ),
        (*ordered, *ordered),
    ).fetchall()
    manifest: list[dict[str, object]] = []
    for row in rows:
        item: dict[str, object] = dict(row)
        table = row["tbl_name"]
        if row["type"] == "table" and table in tables:
            item["foreign_keys"] = [
                tuple(fk) for fk in db.execute('PRAGMA foreign_key_list("{}")'.format(table))
            ]
            item["indexes"] = [
                {
                    "name": index["name"],
                    "unique": index["unique"],
                    "origin": index["origin"],
                    "columns": [
                        tuple(col) for col in db.execute(
                            'PRAGMA index_xinfo("{}")'.format(index["name"])
                        )
                    ],
                }
                for index in db.execute('PRAGMA index_list("{}")'.format(table))
            ]
        manifest.append(item)
    return manifest


def _read_snapshot(
    source: Path, target: Path, expected: dict[str, tuple[str, ...]]
) -> tuple[dict[str, list[dict[str, Any]]], list[dict[str, object]]]:
    _snapshot(source, target)
    with closing(_connect_readonly(target)) as db:
        data = _schema_and_rows(db, expected)
        _validate_schema_contract(db, expected)
        schema = _schema_manifest(db, set(expected))
    return data, schema


def migrate_legacy_results(
    *,
    match_database: str | Path,
    scheduler_database: str | Path,
    destination_database: str | Path,
    migration_id: str,
    now: datetime,
) -> dict[str, object]:
    """Snapshot, validate, and losslessly migrate legacy results tables.

    Canonical observations are copied exactly and separately archived; results
    cursor/events are migrated into the new store. This operation does not activate
    or switch a worker. Run only while the legacy results worker is stopped and
    after taking operator-controlled backups.
    """
    for name, value in (("match_database", match_database),
                        ("scheduler_database", scheduler_database),
                        ("destination_database", destination_database)):
        if not isinstance(value, (str, Path)) or not str(value).strip() or str(value) == ":memory:":
            raise ValueError(f"{name} must be an explicit file path")
    if not isinstance(migration_id, str) or not migration_id.strip():
        raise ValueError("migration_id must be non-empty")
    stamp = _stamp(now)
    raw_match_path = Path(match_database)
    raw_scheduler_path = Path(scheduler_database)
    if raw_match_path.is_symlink() or raw_scheduler_path.is_symlink():
        raise ValueError("legacy source database paths must not be symlinks")
    match_path = raw_match_path.resolve()
    scheduler_path = raw_scheduler_path.resolve()
    destination_path = Path(destination_database).resolve()
    if len({match_path, scheduler_path, destination_path}) != 3:
        raise ValueError("source and destination database paths must be distinct")
    if not match_path.is_file() or not scheduler_path.is_file():
        raise ValueError("both legacy source databases must already exist")
    if destination_path.exists():
        # Destination may be an initialized ResultsPageStore, but never a source.
        pass
    destination_path.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="omegaplus-results-migration-") as tmp:
        match_snapshot = Path(tmp) / "matches.snapshot.sqlite"
        scheduler_snapshot = Path(tmp) / "scheduler.snapshot.sqlite"
        match_data, match_schema = _read_snapshot(
            match_path, match_snapshot, MATCH_TABLES
        )
        scheduler_data, scheduler_schema = _read_snapshot(
            scheduler_path, scheduler_snapshot, SCHEDULER_TABLES
        )

        # Validate legacy cursor cardinality and core values before writing.
        cursor_rows = scheduler_data["results_backfill_cursor"]
        if len(cursor_rows) > 1:
            raise ValueError("legacy results cursor has more than one singleton row")
        if cursor_rows:
            cursor = cursor_rows[0]
            if cursor["singleton"] != 1 or cursor["current_page"] < 1 or cursor["completed"] not in (0, 1):
                raise ValueError("legacy results cursor values are inconsistent")
        for row in match_data["match_observations"]:
            if not row["observation_fingerprint"] or not row["match_id"]:
                raise ValueError("legacy match observation has missing identity/provenance")

        source_manifest = {
            "match": {
                "path": str(match_path), "schema": match_schema, "rows": match_data
            },
            "scheduler": {
                "path": str(scheduler_path), "schema": scheduler_schema, "rows": scheduler_data
            },
        }
        source_digest = _digest(source_manifest)

        # Re-snapshot results-owned tables and schema before the destination transaction.
        # Shared statistics polling tables are excluded from this consistency check.
        match_check, match_schema_check = _read_snapshot(
            match_path, Path(tmp) / "matches.recheck.sqlite", MATCH_TABLES
        )
        scheduler_check, scheduler_schema_check = _read_snapshot(
            scheduler_path, Path(tmp) / "scheduler.recheck.sqlite", SCHEDULER_TABLES
        )
        rechecked_digest = _digest({
            "match": {
                "path": str(match_path), "schema": match_schema_check, "rows": match_check
            },
            "scheduler": {
                "path": str(scheduler_path), "schema": scheduler_schema_check,
                "rows": scheduler_check
            },
        })
        if rechecked_digest != source_digest:
            raise RuntimeError(
                "legacy results source changed during migration; destination was not modified"
            )
        counts = {table: len(rows) for table, rows in
                  {**match_data, **scheduler_data}.items()}

        store = ResultsPageStore(destination_path)
        try:
            with closing(store._connect()) as db:
                db.execute("BEGIN IMMEDIATE")
                prior = db.execute(
                    "SELECT source_digest, completed_at FROM results_page_migrations WHERE migration_id=?",
                    (migration_id,),
                ).fetchone()
                if prior is not None:
                    if prior["source_digest"] != source_digest:
                        db.rollback()
                        raise ValueError("migration ID already exists with different source digests")
                    # A matching migration marker alone is not proof of a complete
                    # destination. Verify its manifest, per-table archive counts,
                    # and database integrity before treating a retry as successful.
                    manifest = db.execute(
                        """SELECT source_digest,row_counts_json FROM legacy_results_migration_manifest
                           WHERE migration_id=?""",
                        (migration_id,),
                    ).fetchone()
                    if manifest is None or manifest["source_digest"] != source_digest:
                        db.rollback()
                        raise RuntimeError("existing migration manifest is missing or inconsistent")
                    try:
                        recorded_counts = json.loads(manifest["row_counts_json"])
                    except (TypeError, json.JSONDecodeError) as exc:
                        db.rollback()
                        raise RuntimeError("existing migration row-count manifest is invalid") from exc
                    if recorded_counts != counts:
                        db.rollback()
                        raise RuntimeError("existing migration row-count manifest does not match sources")
                    actual_rows = db.execute(
                        """SELECT source_table,COUNT(*) AS n FROM legacy_results_migration_rows
                           WHERE migration_id=? GROUP BY source_table""",
                        (migration_id,),
                    ).fetchall()
                    actual_counts = {table: 0 for table in counts}
                    actual_counts.update({row["source_table"]: int(row["n"]) for row in actual_rows})
                    if actual_counts != counts:
                        db.rollback()
                        raise RuntimeError("existing migration archive is incomplete or inconsistent")
                    expected_canonical = [
                        {key: row[key] for key in MATCH_TABLES["match_observations"]}
                        for row in match_data["match_observations"]
                    ]
                    actual_canonical = [
                        dict(row) for row in db.execute(
                            """SELECT observation_id,match_id,kickoff_utc,competition,
                                      home_team,away_team,home_goals,away_goals,source,
                                      retrieved_at_utc,observation_fingerprint,inserted_at_utc
                               FROM match_observations ORDER BY observation_id"""
                        ).fetchall()
                    ]
                    if actual_canonical != expected_canonical:
                        db.rollback()
                        raise RuntimeError("existing canonical observations do not exactly match migration source")
                    if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                        db.rollback()
                        raise RuntimeError("existing destination SQLite integrity check failed")
                    db.commit()
                    return {"status": "already_migrated", "migration_id": migration_id,
                            "source_digest": source_digest, "row_counts": counts}

                # Legacy canonical rows are copied verbatim. Do not recompute
                # fingerprints, normalize timestamps, or alter original row IDs.
                existing_canonical = db.execute(
                    "SELECT COUNT(*) FROM match_observations"
                ).fetchone()[0]
                if existing_canonical != 0:
                    db.rollback()
                    raise RuntimeError(
                        "destination canonical observations are not empty; refusing ambiguous migration"
                    )
                for row in match_data["match_observations"]:
                    db.execute(
                        """INSERT INTO match_observations
                           (observation_id,match_id,kickoff_utc,competition,home_team,
                            away_team,home_goals,away_goals,source,retrieved_at_utc,
                            observation_fingerprint,inserted_at_utc)
                           VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                        tuple(row[column] for column in MATCH_TABLES["match_observations"]),
                    )

                # Archive exact legacy columns and values. JSON preserves original
                # field values without coercion; row identity is explicitly retained.
                db.execute("""CREATE TABLE IF NOT EXISTS legacy_results_migration_rows (
                    migration_id TEXT NOT NULL, source_table TEXT NOT NULL,
                    source_row_id TEXT NOT NULL, row_json TEXT NOT NULL,
                    PRIMARY KEY(migration_id, source_table, source_row_id))""")
                db.execute("""CREATE TABLE IF NOT EXISTS legacy_results_migration_manifest (
                    migration_id TEXT PRIMARY KEY, source_digest TEXT NOT NULL,
                    match_source_path TEXT NOT NULL, scheduler_source_path TEXT NOT NULL,
                    row_counts_json TEXT NOT NULL, schema_version INTEGER NOT NULL,
                    imported_at TEXT NOT NULL)""")
                for table, rows in {**match_data, **scheduler_data}.items():
                    id_column = "observation_id" if table == "match_observations" else (
                        "singleton" if table == "results_backfill_cursor" else "event_id"
                    )
                    for row in rows:
                        db.execute(
                            """INSERT INTO legacy_results_migration_rows
                               (migration_id,source_table,source_row_id,row_json)
                               VALUES (?,?,?,?)""",
                            (migration_id, table, str(row[id_column]),
                             json.dumps(row, sort_keys=True, separators=(",", ":"),
                                        ensure_ascii=False, allow_nan=False)),
                        )
                # Cursor state is operational state: resume from the same page.
                if cursor_rows:
                    current = db.execute(
                        "SELECT * FROM results_page_cursor WHERE singleton=1"
                    ).fetchone()
                    if current is not None:
                        db.rollback()
                        raise ValueError("destination results cursor is already initialized")
                    legacy = cursor_rows[0]
                    db.execute(
                        """INSERT INTO results_page_cursor
                           (singleton,start_date,end_date,current_date,current_page,completed,updated_at)
                           VALUES (?,?,?,?,?,?,?)""",
                        (legacy["singleton"], legacy["start_date"], legacy["end_date"],
                         legacy["current_date"], legacy["current_page"],
                         legacy["completed"], legacy["updated_at"]),
                    )
                db.execute(
                    """INSERT INTO legacy_results_migration_manifest
                       (migration_id,source_digest,match_source_path,scheduler_source_path,
                        row_counts_json,schema_version,imported_at)
                       VALUES (?,?,?,?,?,1,?)""",
                    (migration_id, source_digest, str(match_path), str(scheduler_path),
                     json.dumps(counts, sort_keys=True), stamp),
                )
                db.execute(
                    "INSERT INTO results_page_migrations (migration_id,source_digest,completed_at) VALUES (?,?,?)",
                    (migration_id, source_digest, stamp),
                )
                db.commit()

            # Independent destination verification before reporting completion.
            with closing(store._connect()) as db:
                actual = db.execute(
                    "SELECT source_table, COUNT(*) AS n FROM legacy_results_migration_rows "
                    "WHERE migration_id=? GROUP BY source_table", (migration_id,)
                ).fetchall()
                verified = {table: 0 for table in counts}
                verified.update({row["source_table"]: int(row["n"]) for row in actual})
                if verified != counts:
                    raise RuntimeError("destination migration row-count verification failed")
                expected_canonical = [
                    {key: row[key] for key in MATCH_TABLES["match_observations"]}
                    for row in match_data["match_observations"]
                ]
                actual_canonical = [
                    dict(row) for row in db.execute(
                        """SELECT observation_id,match_id,kickoff_utc,competition,
                                  home_team,away_team,home_goals,away_goals,source,
                                  retrieved_at_utc,observation_fingerprint,inserted_at_utc
                           FROM match_observations ORDER BY observation_id"""
                    ).fetchall()
                ]
                if actual_canonical != expected_canonical:
                    raise RuntimeError("destination canonical observation verification failed")
                manifest = db.execute(
                    "SELECT source_digest FROM legacy_results_migration_manifest WHERE migration_id=?",
                    (migration_id,),
                ).fetchone()
                if manifest is None or manifest["source_digest"] != source_digest:
                    raise RuntimeError("destination migration digest verification failed")
                if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                    raise RuntimeError("destination SQLite integrity check failed")
            return {"status": "migrated", "migration_id": migration_id,
                    "source_digest": source_digest, "row_counts": counts}
        finally:
            # ResultsPageStore opens short-lived connections per operation;
            # it has no persistent connection or close() lifecycle.
            pass

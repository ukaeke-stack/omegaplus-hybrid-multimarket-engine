import sqlite3
import threading

from omegaplus_engine.data.observation_ledger import ObservationLedger


def _create_legacy_database(path):
    with sqlite3.connect(path) as connection:
        connection.executescript(
            """
            CREATE TABLE provider_observations (
                observation_id INTEGER PRIMARY KEY AUTOINCREMENT,
                source_name TEXT NOT NULL,
                source_record_id TEXT NOT NULL,
                observed_at_utc TEXT NOT NULL,
                collector_version TEXT NOT NULL,
                source_endpoint TEXT NOT NULL,
                provider_revision TEXT,
                result_state TEXT,
                kickoff_at_utc TEXT,
                payload_sha256 TEXT NOT NULL,
                raw_payload BLOB NOT NULL,
                UNIQUE (source_name, source_record_id, observed_at_utc, payload_sha256)
            );
            CREATE TABLE observation_processing (
                observation_id INTEGER PRIMARY KEY REFERENCES provider_observations(observation_id),
                status TEXT NOT NULL DEFAULT 'pending',
                contract_id TEXT,
                updated_at_utc TEXT NOT NULL
            );
            """
        )


def test_concurrent_first_start_serializes_legacy_schema_migrations(tmp_path):
    database = tmp_path / "legacy-observations.sqlite"
    _create_legacy_database(database)
    workers = 8
    barrier = threading.Barrier(workers)
    failures = []
    ledgers = []

    def initialize():
        try:
            barrier.wait(timeout=5)
            ledgers.append(ObservationLedger(database))
        except Exception as exc:  # surfaced below with the original exception
            failures.append(exc)

    threads = [threading.Thread(target=initialize) for _ in range(workers)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=15)

    assert all(not thread.is_alive() for thread in threads)
    assert failures == []
    assert len(ledgers) == workers

    with sqlite3.connect(database) as connection:
        observation_columns = {
            row[1] for row in connection.execute("PRAGMA table_info(provider_observations)")
        }
        processing_columns = {
            row[1] for row in connection.execute("PRAGMA table_info(observation_processing)")
        }

    assert {
        "response_status",
        "response_headers_json",
        "approval_reference",
        "rights_review_reference",
        "authorization_valid_from_utc",
        "authorization_valid_until_utc",
    } <= observation_columns
    assert {
        "lease_token",
        "lease_owner",
        "lease_expires_at_utc",
    } <= processing_columns

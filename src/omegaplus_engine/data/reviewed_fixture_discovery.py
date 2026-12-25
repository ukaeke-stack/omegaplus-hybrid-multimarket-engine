"""Auditable candidate snapshots from persisted API-Football fixture observations.

This module never discovers fixtures over the network. It selects exact provider
IDs already persisted by the fixture importer, applies freshness/status/time
bounds, and writes an immutable snapshot before a caller may dispatch polling.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import sqlite3
import uuid

from .reviewed_poll_dispatch import DiscoveredProviderFixture

PROVIDER_ID = "api-football-results-poll"
SOURCE_ID = "api-football"
_ACTIVE_STATUSES = frozenset({
    "NS", "1H", "HT", "2H", "ET", "BT", "P", "LIVE", "INT", "SUSP",
})


def _utc(value: datetime, field: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    return value.astimezone(timezone.utc)


@dataclass(frozen=True, slots=True)
class FixtureDiscoverySnapshot:
    snapshot_id: str
    source_id: str
    captured_at_utc: datetime
    content_sha256: str
    candidates: tuple[DiscoveredProviderFixture, ...]
    observation_ids: tuple[int, ...]


class FixtureDiscoverySnapshotStore:
    """Append-only durable snapshot header and exact candidate membership."""

    def __init__(self, database: str | Path) -> None:
        if str(database) == ":memory:":
            raise ValueError("snapshot store requires file-backed SQLite")
        self.database = str(database)
        with self._connect() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS fixture_discovery_snapshots (
                    snapshot_id TEXT PRIMARY KEY,
                    source_id TEXT NOT NULL,
                    captured_at_utc TEXT NOT NULL,
                    candidate_count INTEGER NOT NULL CHECK(candidate_count >= 0),
                    content_sha256 TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS fixture_discovery_snapshot_items (
                    snapshot_id TEXT NOT NULL,
                    ordinal INTEGER NOT NULL CHECK(ordinal >= 0),
                    provider_id TEXT NOT NULL,
                    provider_fixture_id TEXT NOT NULL,
                    fixture_observation_id INTEGER NOT NULL,
                    observation_fingerprint TEXT NOT NULL,
                    PRIMARY KEY(snapshot_id, ordinal),
                    UNIQUE(snapshot_id, provider_id, provider_fixture_id),
                    FOREIGN KEY(snapshot_id) REFERENCES fixture_discovery_snapshots(snapshot_id)
                );
                CREATE TRIGGER IF NOT EXISTS fixture_discovery_snapshots_no_update
                BEFORE UPDATE ON fixture_discovery_snapshots
                BEGIN SELECT RAISE(ABORT, 'discovery snapshots are append-only'); END;
                CREATE TRIGGER IF NOT EXISTS fixture_discovery_snapshots_no_delete
                BEFORE DELETE ON fixture_discovery_snapshots
                BEGIN SELECT RAISE(ABORT, 'discovery snapshots are append-only'); END;
                CREATE TRIGGER IF NOT EXISTS fixture_discovery_items_no_update
                BEFORE UPDATE ON fixture_discovery_snapshot_items
                BEGIN SELECT RAISE(ABORT, 'discovery snapshot items are append-only'); END;
                CREATE TRIGGER IF NOT EXISTS fixture_discovery_items_no_delete
                BEFORE DELETE ON fixture_discovery_snapshot_items
                BEGIN SELECT RAISE(ABORT, 'discovery snapshot items are append-only'); END;
            """)

    def _connect(self):
        db = sqlite3.connect(self.database, timeout=10, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("PRAGMA synchronous=FULL")
        return db

    def append(self, *, source_id: str, captured_at_utc: datetime,
               items: list[dict]) -> FixtureDiscoverySnapshot:
        if source_id != SOURCE_ID:
            raise ValueError("discovery source is not allowlisted")
        stamp = _utc(captured_at_utc, "captured_at_utc")
        normalized = []
        seen = set()
        for item in items:
            provider_id = item["provider_id"]
            fixture_id = item["provider_fixture_id"]
            observation_id = item["observation_id"]
            fingerprint = item["fingerprint"]
            if provider_id != PROVIDER_ID or not isinstance(fixture_id, str) or not fixture_id.isdigit():
                raise ValueError("invalid provider fixture identity in snapshot")
            if isinstance(observation_id, bool) or not isinstance(observation_id, int) or observation_id < 1:
                raise ValueError("invalid fixture observation ID")
            if not isinstance(fingerprint, str) or not fingerprint.startswith("sha256:"):
                raise ValueError("invalid observation fingerprint")
            identity = (provider_id, fixture_id)
            if identity in seen:
                raise ValueError("duplicate provider fixture in snapshot")
            seen.add(identity)
            normalized.append({
                "provider_id": provider_id,
                "provider_fixture_id": fixture_id,
                "observation_id": observation_id,
                "fingerprint": fingerprint,
            })
        normalized.sort(key=lambda x: (x["provider_id"], int(x["provider_fixture_id"])))
        canonical = json.dumps(normalized, sort_keys=True, separators=(",", ":"))
        digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        snapshot_id = str(uuid.uuid4())
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute(
                "INSERT INTO fixture_discovery_snapshots VALUES (?,?,?,?,?)",
                (snapshot_id, source_id, stamp.isoformat(), len(normalized), digest),
            )
            db.executemany(
                """INSERT INTO fixture_discovery_snapshot_items
                   (snapshot_id,ordinal,provider_id,provider_fixture_id,
                    fixture_observation_id,observation_fingerprint)
                   VALUES (?,?,?,?,?,?)""",
                [(snapshot_id, i, x["provider_id"], x["provider_fixture_id"],
                  x["observation_id"], x["fingerprint"]) for i, x in enumerate(normalized)],
            )
            db.commit()
        return FixtureDiscoverySnapshot(
            snapshot_id, source_id, stamp, digest,
            tuple(DiscoveredProviderFixture(
                x["provider_id"], x["provider_fixture_id"], snapshot_id,
                x["observation_id"], x["fingerprint"],
            ) for x in normalized),
            tuple(x["observation_id"] for x in normalized),
        )


def snapshot_recent_fixtures(*, fixture_store, snapshot_store: FixtureDiscoverySnapshotStore,
                             now: datetime, maximum_observation_age: timedelta = timedelta(minutes=20),
                             kickoff_lookback: timedelta = timedelta(hours=6),
                             kickoff_lookahead: timedelta = timedelta(hours=24)
                             ) -> FixtureDiscoverySnapshot:
    """Persist a bounded snapshot from fresh exact-ID fixture observations.

    Only latest observations for a fixture are considered. The source's recorded
    retrieval time is used as freshness evidence; it is never a result publication
    timestamp. Human-approved binding is still required by the poll dispatcher.
    """
    current = _utc(now, "now")
    for name, value in (("maximum_observation_age", maximum_observation_age),
                        ("kickoff_lookback", kickoff_lookback),
                        ("kickoff_lookahead", kickoff_lookahead)):
        if not isinstance(value, timedelta) or value.total_seconds() < 0:
            raise ValueError(f"{name} must be a non-negative timedelta")
    latest = {}
    for row in fixture_store.all_observations():
        fixture_key = row.get("fixture_id")
        if row.get("source") != SOURCE_ID or not isinstance(fixture_key, str):
            continue
        if not fixture_key.startswith("api-football:"):
            continue
        provider_fixture_id = fixture_key.removeprefix("api-football:")
        if not provider_fixture_id.isdigit() or int(provider_fixture_id) <= 0:
            continue
        retrieved = _utc(datetime.fromisoformat(row["retrieved_at_utc"].replace("Z", "+00:00")),
                         "observation retrieved_at_utc")
        prior = latest.get(fixture_key)
        if prior is None or (retrieved, row["observation_id"]) > (prior[0], prior[1]["observation_id"]):
            latest[fixture_key] = (retrieved, row)
    items = []
    for retrieved, row in latest.values():
        if current - retrieved > maximum_observation_age or retrieved > current:
            continue
        if row["status"].strip().upper() not in _ACTIVE_STATUSES:
            continue
        kickoff = _utc(datetime.fromisoformat(row["kickoff_utc"].replace("Z", "+00:00")),
                       "kickoff_utc")
        if not current - kickoff_lookback <= kickoff <= current + kickoff_lookahead:
            continue
        items.append({
            "provider_id": PROVIDER_ID,
            "provider_fixture_id": row["fixture_id"].removeprefix("api-football:"),
            "observation_id": row["observation_id"],
            "fingerprint": row["fingerprint"],
        })
    return snapshot_store.append(source_id=SOURCE_ID, captured_at_utc=current, items=items)

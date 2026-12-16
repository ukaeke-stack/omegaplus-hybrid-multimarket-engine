"""Fail-closed settlement from re-verified, independently reconciled evidence."""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sqlite3
import threading
from typing import Mapping

from omegaplus_engine.data.result_evidence_store import ImmutableResultEvidenceStore
from omegaplus_engine.data.result_normalization import AuthenticatedResultNormalizer
from omegaplus_engine.data.results_verification import (
    ResultSourceTrustPolicy,
    reconcile_result_sources,
)


def _json(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _sha(value: object) -> str:
    return "sha256:" + hashlib.sha256(_json(value).encode("utf-8")).hexdigest()


class VerifiedSettlementAuditStore:
    """Append-only audit events; this is not tamper-proof WORM storage."""

    def __init__(self, database: str | Path = ":memory:") -> None:
        self.database = str(database)
        if self.database != ":memory:":
            Path(self.database).parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(self.database, isolation_level=None, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._lock = threading.RLock()
        if self.database != ":memory:":
            self._db.execute("PRAGMA journal_mode = WAL")
            self._db.execute("PRAGMA synchronous = FULL")
        self._db.executescript("""
            CREATE TABLE IF NOT EXISTS verified_settlement_events (
                event_id INTEGER PRIMARY KEY AUTOINCREMENT,
                event_key TEXT NOT NULL,
                event_type TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                event_fingerprint TEXT NOT NULL,
                recorded_at_utc TEXT NOT NULL,
                UNIQUE(event_key, event_type)
            );
            CREATE TRIGGER IF NOT EXISTS verified_settlement_events_no_update
                BEFORE UPDATE ON verified_settlement_events
                BEGIN SELECT RAISE(ABORT, 'verified settlement events are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS verified_settlement_events_no_delete
                BEFORE DELETE ON verified_settlement_events
                BEGIN SELECT RAISE(ABORT, 'verified settlement events are append-only'); END;
        """)

    def close(self) -> None:
        with self._lock:
            self._db.close()

    def append(self, event_key: str, event_type: str, payload: Mapping[str, object]) -> dict:
        if not isinstance(event_key, str) or not event_key.strip():
            raise ValueError("event_key must be non-empty")
        if event_type not in {"settlement_authorized", "settlement_recorded"}:
            raise ValueError("unsupported verified settlement event type")
        encoded = _json(dict(payload))
        fingerprint = "sha256:" + hashlib.sha256(encoded.encode("utf-8")).hexdigest()
        now = datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                self._db.execute(
                    """INSERT OR IGNORE INTO verified_settlement_events
                       (event_key, event_type, payload_json, event_fingerprint, recorded_at_utc)
                       VALUES (?, ?, ?, ?, ?)""",
                    (event_key.strip(), event_type, encoded, fingerprint, now),
                )
                row = self._db.execute(
                    "SELECT * FROM verified_settlement_events WHERE event_key=? AND event_type=?",
                    (event_key.strip(), event_type),
                ).fetchone()
                if row is None or row["payload_json"] != encoded:
                    raise ValueError("conflicting replay for verified settlement audit event")
                self._db.execute("COMMIT")
                return dict(row)
            except Exception:
                self._db.execute("ROLLBACK")
                raise

    def list_events(self, event_key: str) -> tuple[dict, ...]:
        with self._lock:
            rows = self._db.execute(
                "SELECT * FROM verified_settlement_events WHERE event_key=? ORDER BY event_id",
                (event_key,),
            ).fetchall()
        return tuple(dict(row) for row in rows)


class VerifiedResultSettlementService:
    """Re-verify stored evidence, reconcile it, then settle a shadow forecast.

    Callers provide source -> evidence ID selections, never MatchRecord or
    VerifiedResultConsensus objects. The service constructs both internally.
    """

    def __init__(
        self,
        *,
        evidence_stores: Mapping[str, ImmutableResultEvidenceStore],
        normalizers: Mapping[str, AuthenticatedResultNormalizer],
        trust_policy: ResultSourceTrustPolicy,
        settlement_ledger: object,
        audit_store: VerifiedSettlementAuditStore,
    ) -> None:
        if not isinstance(evidence_stores, Mapping) or not evidence_stores:
            raise ValueError("evidence_stores must map trusted source IDs to evidence stores")
        if not isinstance(normalizers, Mapping) or not normalizers:
            raise ValueError("normalizers must map trusted source IDs to configured normalizers")
        if not isinstance(trust_policy, ResultSourceTrustPolicy):
            raise ValueError("trust_policy must be a ResultSourceTrustPolicy")
        if not callable(getattr(settlement_ledger, "settle_from_match_record", None)):
            raise ValueError("settlement_ledger must expose settle_from_match_record")
        if not isinstance(audit_store, VerifiedSettlementAuditStore):
            raise ValueError("audit_store must be a VerifiedSettlementAuditStore")
        configured = set(trust_policy.trusted_source_ids)
        if set(evidence_stores) != configured or set(normalizers) != configured:
            raise ValueError("stores and normalizers must cover exactly the trusted source IDs")
        if any(not isinstance(item, ImmutableResultEvidenceStore) for item in evidence_stores.values()):
            raise ValueError("every evidence store must be an ImmutableResultEvidenceStore")
        if any(not isinstance(item, AuthenticatedResultNormalizer) for item in normalizers.values()):
            raise ValueError("every normalizer must be an AuthenticatedResultNormalizer")
        self.evidence_stores = dict(evidence_stores)
        self.normalizers = dict(normalizers)
        self.trust_policy = trust_policy
        self.settlement_ledger = settlement_ledger
        self.audit_store = audit_store

    def settle(
        self,
        market_id: str,
        candidate_id: str,
        evidence_ids_by_source: Mapping[str, int],
    ) -> dict:
        if not isinstance(evidence_ids_by_source, Mapping) or not evidence_ids_by_source:
            raise ValueError("evidence_ids_by_source must select stored evidence for each source")
        if len(set(evidence_ids_by_source.values())) != len(evidence_ids_by_source):
            raise ValueError("one evidence row cannot be reused for multiple sources")
        records = []
        evidence_provenance = []
        for source_id, evidence_id in evidence_ids_by_source.items():
            if source_id not in self.trust_policy.trusted_source_ids:
                raise ValueError(f"untrusted result source: {source_id}")
            if isinstance(evidence_id, bool) or not isinstance(evidence_id, int) or evidence_id < 1:
                raise ValueError("evidence IDs must be positive integers")
            row = self.evidence_stores[source_id].get(evidence_id)
            if row is None:
                raise LookupError(f"stored result evidence not found for source {source_id}")
            if row.source_id != source_id:
                raise PermissionError("stored evidence source identity does not match its configured store")
            record = self.normalizers[source_id].normalize(row)
            if record.source != source_id:
                raise PermissionError("normalized result source identity mismatch")
            records.append(record)
            evidence_provenance.append({
                "evidence_id": row.evidence_id,
                "source_id": row.source_id,
                "key_id": row.key_id,
                "payload_sha256": row.payload_sha256,
                "provider_timestamp": row.provider_timestamp.isoformat().replace("+00:00", "Z"),
                "verified_at_utc": row.verified_at_utc.isoformat().replace("+00:00", "Z"),
            })

        consensus = reconcile_result_sources(records, self.trust_policy)
        match = consensus.match_record
        source_groups = dict(self.trust_policy.source_independence_groups)
        provenance = {
            "market_id": market_id,
            "candidate_id": candidate_id,
            "fixture": {
                "match_id": match.match_id,
                "kickoff_utc": match.kickoff_utc.isoformat().replace("+00:00", "Z"),
                "competition": match.competition,
                "home_team": match.home_team,
                "away_team": match.away_team,
                "home_goals": match.home_goals,
                "away_goals": match.away_goals,
            },
            "consensus_fingerprint": consensus.consensus_fingerprint,
            "policy_version": consensus.policy_version,
            "source_ids": list(consensus.source_ids),
            "independence_group_ids": list(consensus.independence_group_ids),
            "evidence": sorted(evidence_provenance, key=lambda item: item["source_id"]),
        }
        event_key = _sha({
            "market_id": market_id,
            "candidate_id": candidate_id,
            "match_id": match.match_id,
            "consensus_fingerprint": consensus.consensus_fingerprint,
        })
        self.audit_store.append(event_key, "settlement_authorized", provenance)
        settlement = self.settlement_ledger.settle_from_match_record(
            market_id, candidate_id, match
        )
        recorded = {
            **provenance,
            "settlement_fingerprint": settlement.get("settlement_fingerprint"),
            "settlement_status": settlement.get("status"),
        }
        self.audit_store.append(event_key, "settlement_recorded", recorded)
        return {
            "status": settlement.get("status"),
            "settlement_fingerprint": settlement.get("settlement_fingerprint"),
            "consensus_fingerprint": consensus.consensus_fingerprint,
            "audit_event_key": event_key,
            "source_ids": consensus.source_ids,
            "independence_group_ids": consensus.independence_group_ids,
            "match_id": match.match_id,
            "outcome": match.over_2_5,
        }

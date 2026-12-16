"""Fail-closed publication gate for independently verified match results."""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sqlite3
import threading
from typing import Any, Mapping

from omegaplus_engine.data.conflict_review_queue import ConflictReviewQueue
from omegaplus_engine.data.match_identity import MatchIdentityCrosswalk
from omegaplus_engine.data.results_verification import VerifiedResultConsensus, ResultSourceTrustPolicy
from omegaplus_engine.data.result_publication_gate import verify_result_for_publication
from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.data.observation_store import MatchObservationStore
from omegaplus_engine.data.source_registry import DataSource, SourcePurpose, require_source_permission


def _utc(value: datetime) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("published_at_utc must be timezone-aware")
    return value.astimezone(timezone.utc)


def _stamp(value: datetime) -> str:
    return _utc(value).isoformat(timespec="microseconds").replace("+00:00", "Z")


class VerifiedResultPublicationGate:
    """Publish consensus results only after identity, source and conflict checks.

    The gate records immutable publication receipts. It does not authenticate
    reviewers/providers, independently validate evidence URLs, or settle bets.
    """

    def __init__(self, database: str | Path, *, timeout_seconds: float = 10.0) -> None:
        self.database = str(database)
        if isinstance(timeout_seconds, bool) or not isinstance(timeout_seconds, (int, float)) or timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be positive")
        if self.database != ":memory:":
            Path(self.database).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._db = sqlite3.connect(self.database, timeout=float(timeout_seconds), isolation_level=None, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        if self.database != ":memory:":
            self._db.execute("PRAGMA journal_mode = WAL")
            self._db.execute("PRAGMA synchronous = FULL")
        self._db.executescript("""
            CREATE TABLE IF NOT EXISTS verified_result_publications (
                publication_id INTEGER PRIMARY KEY AUTOINCREMENT,
                canonical_match_id TEXT NOT NULL UNIQUE,
                consensus_fingerprint TEXT NOT NULL UNIQUE,
                payload_json TEXT NOT NULL,
                published_at_utc TEXT NOT NULL
            );
            CREATE TRIGGER IF NOT EXISTS verified_publications_no_update
                BEFORE UPDATE ON verified_result_publications
                BEGIN SELECT RAISE(ABORT, 'publication receipts are immutable'); END;
            CREATE TRIGGER IF NOT EXISTS verified_publications_no_delete
                BEFORE DELETE ON verified_result_publications
                BEGIN SELECT RAISE(ABORT, 'publication receipts are immutable'); END;
        """)

    def close(self) -> None:
        with self._lock:
            self._db.close()

    def __enter__(self) -> "VerifiedResultPublicationGate":
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def publish(
        self,
        consensus: VerifiedResultConsensus,
        *,
        source_identities: Mapping[str, str],
        source_registry: Mapping[str, DataSource],
        trust_policy: ResultSourceTrustPolicy,
        identity_crosswalk: MatchIdentityCrosswalk,
        conflict_queue: ConflictReviewQueue,
        observation_store: MatchObservationStore,
        published_at_utc: datetime,
        source_purpose: SourcePurpose = "acquisition",
    ) -> dict[str, Any]:
        if not isinstance(consensus, VerifiedResultConsensus):
            raise ValueError("consensus must be a VerifiedResultConsensus")
        if not isinstance(source_identities, Mapping) or not isinstance(source_registry, Mapping):
            raise ValueError("source identities and registry must be mappings")
        if not isinstance(trust_policy, ResultSourceTrustPolicy):
            raise ValueError("trust_policy must be a ResultSourceTrustPolicy")
        if not isinstance(identity_crosswalk, MatchIdentityCrosswalk):
            raise ValueError("identity_crosswalk must be a MatchIdentityCrosswalk")
        if not isinstance(conflict_queue, ConflictReviewQueue):
            raise ValueError("conflict_queue must be a ConflictReviewQueue")
        if not isinstance(observation_store, MatchObservationStore):
            raise ValueError("observation_store must be a MatchObservationStore")
        if source_purpose not in {"acquisition", "research", "model_training", "commercial_use"}:
            raise ValueError("unsupported source purpose")

        match = consensus.match_record
        canonical_id = match.match_id
        if not isinstance(canonical_id, str) or not canonical_id.strip():
            raise ValueError("consensus canonical match ID is missing")
        source_ids = tuple(sorted(consensus.source_ids))
        if len(source_ids) < 2 or len(set(source_ids)) != len(source_ids):
            raise ValueError("consensus must contain at least two unique sources")
        if set(source_identities) != set(source_ids):
            raise ValueError("source_identities must cover exactly the consensus sources")

        published_dt = _utc(published_at_utc)
        published = _stamp(published_dt)
        checked_identities: dict[str, str] = {}
        checked_observations: list[dict[str, Any]] = []
        observation_rows = []
        approved_ids: dict[tuple[str, str], str] = {}
        for source_id in source_ids:
            external_id = source_identities[source_id]
            if not isinstance(external_id, str) or not external_id.strip():
                raise ValueError(f"external match ID missing for source {source_id}")
            source = source_registry.get(source_id)
            if not isinstance(source, DataSource):
                raise PermissionError(f"source {source_id!r} is not registered")
            require_source_permission(source, source_purpose)
            mapped = identity_crosswalk.canonical_id(source_id, external_id.strip())
            if mapped != canonical_id:
                raise PermissionError(
                    f"source identity {source_id}:{external_id} is not actively approved "
                    f"for canonical match {canonical_id}"
                )
            checked_identities[source_id] = external_id.strip()
            approved_ids[(source_id, external_id.strip())] = canonical_id
            observation = observation_store.latest(source_id, "result", external_id.strip())
            if observation is None:
                raise PermissionError(
                    f"source {source_id} has no latest result observation for {external_id}"
                )
            observed_at = _utc(observation.observed_at_utc)
            observation_rows.append(observation)
            if observed_at < _utc(match.kickoff_utc) or observed_at > published_dt:
                raise PermissionError(
                    f"source {source_id} result observation is outside the publication time window"
                )
            payload = observation.payload
            status = payload.get("status")
            if not isinstance(status, str) or status.strip().lower() not in {"finished", "completed", "ft"}:
                raise PermissionError(f"source {source_id} latest result observation is not finished")
            if payload.get("home_goals") != match.home_goals or payload.get("away_goals") != match.away_goals:
                raise PermissionError(f"source {source_id} latest result observation score differs from consensus")
            for field in ("competition", "home_team", "away_team"):
                if field in payload and payload[field] != getattr(match, field):
                    raise PermissionError(f"source {source_id} latest result observation {field} differs from consensus")
            if "kickoff_utc" in payload:
                try:
                    observed_kickoff = _utc(datetime.fromisoformat(str(payload["kickoff_utc"]).replace("Z", "+00:00")))
                except (TypeError, ValueError) as exc:
                    raise PermissionError(f"source {source_id} latest result observation has invalid kickoff_utc") from exc
                if observed_kickoff != _utc(match.kickoff_utc):
                    raise PermissionError(f"source {source_id} latest result observation kickoff differs from consensus")
            checked_observations.append({
                "source_id": source_id,
                "observation_id": observation.observation_id,
                "payload_sha256": observation.payload_sha256,
                "observed_at_utc": _stamp(observed_at),
            })

        # Reuse the established evidence gate so current cross-source
        # disagreements are persisted before any publication receipt is written.
        source_records = [
            MatchRecord(
                match_id=checked_identities[source_id],
                kickoff_utc=match.kickoff_utc,
                competition=match.competition,
                home_team=match.home_team,
                away_team=match.away_team,
                home_goals=match.home_goals,
                away_goals=match.away_goals,
                source=source_id,
                retrieved_at_utc=observation.observed_at_utc,
            )
            for source_id, observation in zip(source_ids, observation_rows, strict=True)
        ]
        checked_consensus = verify_result_for_publication(
            source_records,
            canonical_match_id=canonical_id,
            approved_canonical_ids=approved_ids,
            observations=observation_rows,
            trust_policy=trust_policy,
            conflict_queue=conflict_queue,
            checked_at_utc=published_dt,
        )
        if (
            checked_consensus.source_ids != source_ids
            or checked_consensus.match_record.home_goals != match.home_goals
            or checked_consensus.match_record.away_goals != match.away_goals
            or checked_consensus.match_record.kickoff_utc != match.kickoff_utc
            or checked_consensus.match_record.competition != match.competition
            or checked_consensus.match_record.home_team != match.home_team
            or checked_consensus.match_record.away_team != match.away_team
            or checked_consensus.policy_version != consensus.policy_version
        ):
            raise PermissionError("latest evidence does not reproduce the supplied consensus")

        blocking = [
            item for item in conflict_queue.list_conflicts(blocking_only=True)
            if item["snapshot"].get("canonical_match_id") == canonical_id
        ]
        if blocking:
            raise PermissionError(
                f"canonical match {canonical_id} has {len(blocking)} unresolved observation conflict(s)"
            )

        payload = {
            "canonical_match_id": canonical_id,
            "consensus_fingerprint": consensus.consensus_fingerprint,
            "policy_version": consensus.policy_version,
            "source_ids": list(source_ids),
            "source_identities": checked_identities,
            "latest_observations": checked_observations,
            "fixture": {
                "kickoff_utc": _stamp(match.kickoff_utc),
                "competition": match.competition,
                "home_team": match.home_team,
                "away_team": match.away_team,
                "home_goals": match.home_goals,
                "away_goals": match.away_goals,
            },
        }
        encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
        digest = hashlib.sha256(encoded.encode("utf-8")).hexdigest()
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                existing = self._db.execute(
                    "SELECT * FROM verified_result_publications WHERE canonical_match_id=?",
                    (canonical_id,),
                ).fetchone()
                if existing is not None:
                    if existing["consensus_fingerprint"] != consensus.consensus_fingerprint:
                        raise ValueError("a different result is already published for this canonical match")
                    self._db.commit()
                    return self._receipt(existing)
                self._db.execute(
                    """INSERT INTO verified_result_publications
                    (canonical_match_id,consensus_fingerprint,payload_json,published_at_utc)
                    VALUES(?,?,?,?)""",
                    (canonical_id, consensus.consensus_fingerprint, encoded, published),
                )
                row = self._db.execute(
                    "SELECT * FROM verified_result_publications WHERE canonical_match_id=?",
                    (canonical_id,),
                ).fetchone()
                self._db.commit()
                return self._receipt(row)
            except Exception:
                self._db.rollback()
                raise

    @staticmethod
    def _receipt(row: sqlite3.Row) -> dict[str, Any]:
        payload = json.loads(row["payload_json"])
        return {
            "publication_id": row["publication_id"],
            "canonical_match_id": row["canonical_match_id"],
            "consensus_fingerprint": row["consensus_fingerprint"],
            "payload": payload,
            "published_at_utc": row["published_at_utc"],
            "receipt_sha256": hashlib.sha256(row["payload_json"].encode("utf-8")).hexdigest(),
        }

    def get(self, canonical_match_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._db.execute(
                "SELECT * FROM verified_result_publications WHERE canonical_match_id=?",
                (canonical_match_id,),
            ).fetchone()
            return self._receipt(row) if row else None

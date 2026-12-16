"""Pre-authorized champion state and promotion/rollback audit ledger.

This module records which validated strategy configuration is the champion for
a market. It does not deploy code or change the prediction runtime. A separate
runtime integration must consume the champion snapshot before production use.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import sqlite3
import threading
from typing import Mapping

from omegaplus_engine.strategy.contracts import StrategyCandidate
from omegaplus_engine.strategy.evidence_partition import FixturePartitionManifest, assess_registered_promotion_eligibility_with_partitions
from omegaplus_engine.strategy.promotion import IndependentValidationEvidence, PromotionPolicy, ProspectiveShadowEvidence
from omegaplus_engine.strategy.registry import ExperimentRegistry
from omegaplus_engine.strategy.market_eligibility import MarketEligibilityRegistry


def _utc(value: datetime, name: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name} must be timezone-aware")
    return value.astimezone(timezone.utc)


def _fingerprint(value: str, name: str) -> str:
    if not isinstance(value, str) or not value.startswith("sha256:") or len(value) != 71:
        raise ValueError(f"{name} must be a SHA-256 fingerprint")
    try:
        int(value[7:], 16)
    except ValueError as exc:
        raise ValueError(f"{name} must be a SHA-256 fingerprint") from exc
    return value


@dataclass(frozen=True, slots=True)
class AutoPromotionAuthorization:
    """One-time, bounded authorization for unattended champion changes."""

    authorization_id: str
    actor: str
    policy_version: str
    allowed_market_ids: tuple[str, ...]
    max_promotions_per_30_days: int
    minimum_hours_between_promotions: int
    valid_from_utc: datetime
    expires_at_utc: datetime
    enabled: bool = False
    allow_automatic_rollback: bool = True

    def __post_init__(self) -> None:
        for name in ("authorization_id", "actor", "policy_version"):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{name} must be non-empty")
        if self.actor.strip().casefold() in {"system", "automated", "anonymous"}:
            raise ValueError("authorization must identify an accountable human actor")
        try:
            raw_markets = tuple(self.allowed_market_ids)
        except TypeError as exc:
            raise ValueError("allowed_market_ids must be an iterable of market IDs") from exc
        if not raw_markets or any(not isinstance(item, str) or not item.strip() for item in raw_markets):
            raise ValueError("allowed_market_ids must contain non-empty market IDs")
        if len(raw_markets) != len(set(raw_markets)):
            raise ValueError("allowed_market_ids must not contain duplicates")
        markets = tuple(sorted(raw_markets))
        object.__setattr__(self, "allowed_market_ids", markets)
        for name in ("max_promotions_per_30_days", "minimum_hours_between_promotions"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                raise ValueError(f"{name} must be a positive integer")
        start = _utc(self.valid_from_utc, "valid_from_utc")
        end = _utc(self.expires_at_utc, "expires_at_utc")
        if end <= start:
            raise ValueError("authorization expiry must follow its start")
        object.__setattr__(self, "valid_from_utc", start)
        object.__setattr__(self, "expires_at_utc", end)
        if not isinstance(self.enabled, bool) or not isinstance(self.allow_automatic_rollback, bool):
            raise ValueError("authorization flags must be boolean")

    def to_dict(self) -> dict:
        return {
            "authorization_id": self.authorization_id,
            "actor": self.actor,
            "policy_version": self.policy_version,
            "allowed_market_ids": list(self.allowed_market_ids),
            "max_promotions_per_30_days": self.max_promotions_per_30_days,
            "minimum_hours_between_promotions": self.minimum_hours_between_promotions,
            "valid_from_utc": self.valid_from_utc.isoformat().replace("+00:00", "Z"),
            "expires_at_utc": self.expires_at_utc.isoformat().replace("+00:00", "Z"),
            "enabled": self.enabled,
            "allow_automatic_rollback": self.allow_automatic_rollback,
        }


class ChampionRegistry:
    """Transactional champion pointer with immutable versions and audit events."""

    def __init__(self, database: str | Path = ":memory:") -> None:
        self._connection = sqlite3.connect(str(database), check_same_thread=False, isolation_level=None)
        self._connection.row_factory = sqlite3.Row
        self._connection.execute("PRAGMA foreign_keys = ON")
        self._lock = threading.RLock()
        self._initialize()

    def _initialize(self) -> None:
        self._connection.executescript("""
            CREATE TABLE IF NOT EXISTS promotion_authorizations (
                authorization_id TEXT PRIMARY KEY,
                payload_json TEXT NOT NULL,
                registered_at_utc TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS champion_versions (
                version_id TEXT PRIMARY KEY,
                market_id TEXT NOT NULL,
                candidate_id TEXT NOT NULL,
                strategy_family TEXT NOT NULL,
                candidate_json TEXT NOT NULL,
                artifact_fingerprint TEXT NOT NULL,
                created_at_utc TEXT NOT NULL,
                UNIQUE(market_id, candidate_id, artifact_fingerprint)
            );
            CREATE TABLE IF NOT EXISTS champions (
                market_id TEXT PRIMARY KEY,
                version_id TEXT NOT NULL REFERENCES champion_versions(version_id),
                promoted_at_utc TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS champion_events (
                event_id TEXT PRIMARY KEY,
                market_id TEXT NOT NULL,
                event_type TEXT NOT NULL CHECK(event_type IN ('promotion', 'rollback')),
                previous_version_id TEXT,
                new_version_id TEXT NOT NULL REFERENCES champion_versions(version_id),
                authorization_id TEXT NOT NULL REFERENCES promotion_authorizations(authorization_id),
                assessment_fingerprint TEXT NOT NULL,
                actor TEXT NOT NULL,
                note TEXT NOT NULL,
                occurred_at_utc TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_champion_events_market_time
                ON champion_events(market_id, occurred_at_utc, event_id);
            CREATE TRIGGER IF NOT EXISTS promotion_authorizations_no_update
                BEFORE UPDATE ON promotion_authorizations
                BEGIN SELECT RAISE(ABORT, 'promotion authorizations are immutable'); END;
            CREATE TRIGGER IF NOT EXISTS promotion_authorizations_no_delete
                BEFORE DELETE ON promotion_authorizations
                BEGIN SELECT RAISE(ABORT, 'promotion authorizations are immutable'); END;
            CREATE TRIGGER IF NOT EXISTS champion_versions_no_update
                BEFORE UPDATE ON champion_versions
                BEGIN SELECT RAISE(ABORT, 'champion versions are immutable'); END;
            CREATE TRIGGER IF NOT EXISTS champion_versions_no_delete
                BEFORE DELETE ON champion_versions
                BEGIN SELECT RAISE(ABORT, 'champion versions are immutable'); END;
            CREATE TRIGGER IF NOT EXISTS champion_events_no_update
                BEFORE UPDATE ON champion_events
                BEGIN SELECT RAISE(ABORT, 'champion events are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS champion_events_no_delete
                BEFORE DELETE ON champion_events
                BEGIN SELECT RAISE(ABORT, 'champion events are append-only'); END;
        """)

    def close(self) -> None:
        with self._lock:
            self._connection.close()

    def register_authorization(
        self, authorization: AutoPromotionAuthorization, *, registered_at_utc: datetime
    ) -> str:
        if not isinstance(authorization, AutoPromotionAuthorization):
            raise ValueError("authorization must be an AutoPromotionAuthorization")
        if not authorization.enabled:
            raise ValueError("disabled authorization cannot be registered for automatic promotion")
        registered = _utc(registered_at_utc, "registered_at_utc")
        payload = authorization.to_dict()
        encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)
        with self._lock:
            self._connection.execute("BEGIN IMMEDIATE")
            try:
                existing = self._connection.execute(
                    "SELECT payload_json FROM promotion_authorizations WHERE authorization_id = ?",
                    (authorization.authorization_id,),
                ).fetchone()
                if existing is not None:
                    if existing["payload_json"] != encoded:
                        raise ValueError("authorization ID already exists with different terms")
                    self._connection.execute("COMMIT")
                    return authorization.authorization_id
                self._connection.execute(
                    "INSERT INTO promotion_authorizations VALUES (?, ?, ?)",
                    (authorization.authorization_id, encoded, registered.isoformat().replace("+00:00", "Z")),
                )
                self._connection.execute("COMMIT")
                return authorization.authorization_id
            except Exception:
                self._connection.execute("ROLLBACK")
                raise

    def _authorization_locked(self, authorization_id: str, now: datetime) -> AutoPromotionAuthorization:
        row = self._connection.execute(
            "SELECT payload_json FROM promotion_authorizations WHERE authorization_id = ?",
            (authorization_id,),
        ).fetchone()
        if row is None:
            raise KeyError(f"unknown promotion authorization: {authorization_id}")
        payload = json.loads(row["payload_json"])
        authorization = AutoPromotionAuthorization(
            authorization_id=payload["authorization_id"],
            actor=payload["actor"],
            policy_version=payload["policy_version"],
            allowed_market_ids=tuple(payload["allowed_market_ids"]),
            max_promotions_per_30_days=payload["max_promotions_per_30_days"],
            minimum_hours_between_promotions=payload["minimum_hours_between_promotions"],
            valid_from_utc=datetime.fromisoformat(payload["valid_from_utc"].replace("Z", "+00:00")),
            expires_at_utc=datetime.fromisoformat(payload["expires_at_utc"].replace("Z", "+00:00")),
            enabled=payload["enabled"],
            allow_automatic_rollback=payload["allow_automatic_rollback"],
        )
        if not authorization.enabled or not authorization.valid_from_utc <= now < authorization.expires_at_utc:
            raise PermissionError("promotion authorization is disabled or outside its validity window")
        return authorization

    @staticmethod
    def _event_id(payload: dict) -> str:
        encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)
        return "champion_event_" + hashlib.sha256(encoded.encode("utf-8")).hexdigest()[:24]

    def promote(
        self,
        candidate: StrategyCandidate,
        assessment: Mapping,
        *,
        authorization_id: str,
        occurred_at_utc: datetime,
    ) -> dict:
        """Reject caller-assembled assessments; use registry-bound evidence instead."""
        raise PermissionError(
            "direct assessment mappings are disabled; use promote_from_registered_evidence"
        )

    def promote_from_registered_evidence(
        self,
        candidate: StrategyCandidate,
        *,
        experiment_registry: ExperimentRegistry,
        experiment_id: str,
        holdout: IndependentValidationEvidence,
        shadow_ledger: ShadowForecastLedger,
        policy: PromotionPolicy,
        partitions: FixturePartitionManifest,
        eligibility_registry: MarketEligibilityRegistry,
        authorization_id: str,
        occurred_at_utc: datetime,
    ) -> dict:
        """Verify registered research and independent partitions before champion update."""
        if not isinstance(candidate, StrategyCandidate):
            raise ValueError("candidate must be a StrategyCandidate")
        if not isinstance(eligibility_registry, MarketEligibilityRegistry):
            raise ValueError("eligibility_registry must be a MarketEligibilityRegistry")
        assessment = assess_registered_promotion_eligibility_with_partitions(
            experiment_registry, experiment_id, holdout, shadow_ledger, policy, partitions,
        )
        if assessment.get("eligible_for_human_promotion_review") is not True:
            raise PermissionError("candidate has not passed the research, holdout, and shadow evidence gate")
        if assessment.get("candidate_id") != candidate.candidate_id:
            raise ValueError("verified assessment candidate does not match the proposed champion")
        if assessment.get("candidate_artifact_fingerprint") != candidate.artifact_fingerprint:
            raise ValueError("verified assessment does not bind the exact candidate artifact")
        if assessment.get("experiment_id") != experiment_id:
            raise ValueError("verified assessment does not match the requested experiment")
        if assessment.get("market_id") != candidate.market_id:
            raise ValueError("verified assessment market does not match the proposed champion")
        return self._promote_verified(
            candidate, assessment, eligibility_registry=eligibility_registry,
            authorization_id=authorization_id,
            occurred_at_utc=occurred_at_utc,
        )

    def _promote_verified(
        self,
        candidate: StrategyCandidate,
        assessment: Mapping,
        *,
        eligibility_registry: MarketEligibilityRegistry,
        authorization_id: str,
        occurred_at_utc: datetime,
    ) -> dict:
        """Advance the champion pointer only under an active pre-authorized policy.

        The assessment must come from the independent holdout/shadow evidence gate.
        This records a champion configuration; it does not deploy code or update
        the prediction-serving runtime.
        """
        if not isinstance(candidate, StrategyCandidate):
            raise ValueError("candidate must be a StrategyCandidate")
        if not isinstance(assessment, Mapping):
            raise ValueError("assessment must be a mapping")
        if not isinstance(eligibility_registry, MarketEligibilityRegistry):
            raise ValueError("eligibility_registry must be a MarketEligibilityRegistry")
        if assessment.get("market_id") != candidate.market_id:
            raise ValueError("assessment market does not match the proposed champion")
        if assessment.get("candidate_id") != candidate.candidate_id:
            raise ValueError("assessment candidate does not match the proposed champion")
        if assessment.get("eligible_for_human_promotion_review") is not True:
            raise PermissionError("candidate has not passed the research, holdout, and shadow evidence gate")
        if assessment.get("promotion_eligible") is not False or assessment.get("deployment_authorized") is not False:
            raise PermissionError("assessment must remain a non-deployment evidence decision")
        if assessment.get("fixture_partition_verified") is not True:
            raise PermissionError("fixture-level evidence partition verification is required")
        if assessment.get("candidate_artifact_fingerprint") != candidate.artifact_fingerprint:
            raise ValueError("assessment does not bind the exact candidate artifact")
        for field in ("experiment_id", "research_artifact_id", "research_artifact_fingerprint",
                      "fixture_partition_fingerprint"):
            if not isinstance(assessment.get(field), str) or not assessment[field].strip():
                raise ValueError(f"verified assessment is missing {field}")
        assessment_payload = dict(assessment)
        assessment_fingerprint = _fingerprint(
            assessment_payload.pop("assessment_fingerprint", None), "assessment_fingerprint"
        )
        expected_fingerprint = "sha256:" + hashlib.sha256(
            json.dumps(assessment_payload, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
        ).hexdigest()
        if assessment_fingerprint != expected_fingerprint:
            raise ValueError("verified assessment fingerprint does not match its contents")
        occurred = _utc(occurred_at_utc, "occurred_at_utc")
        candidate_payload = candidate.to_dict()
        candidate_json = json.dumps(candidate_payload, sort_keys=True, separators=(",", ":"), allow_nan=False)
        artifact_fingerprint = "sha256:" + hashlib.sha256(candidate_json.encode("utf-8")).hexdigest()
        version_id = "champion_" + hashlib.sha256(
            f"{candidate.market_id}:{candidate.candidate_id}:{artifact_fingerprint}".encode("utf-8")
        ).hexdigest()[:24]

        with self._lock:
            self._connection.execute("BEGIN IMMEDIATE")
            try:
                authorization = self._authorization_locked(authorization_id, occurred)
                if assessment.get("policy_version") != authorization.policy_version:
                    raise PermissionError("authorization policy version does not match registered evidence policy")
                if candidate.market_id not in authorization.allowed_market_ids:
                    raise PermissionError("market is outside the pre-authorized market allowlist")
                market_eligibility = eligibility_registry.get_state(candidate.market_id)
                if market_eligibility.get("eligible") is not True:
                    raise PermissionError(
                        "market is not approved for champion promotion: "
                        f"{market_eligibility.get('state')}"
                    )
                if market_eligibility.get("evidence_fingerprint") != assessment_fingerprint:
                    raise PermissionError(
                        "market approval does not bind this exact promotion assessment"
                    )
                previous = self._connection.execute(
                    "SELECT version_id FROM champions WHERE market_id = ?", (candidate.market_id,)
                ).fetchone()
                previous_version_id = previous["version_id"] if previous else None
                if previous_version_id is not None:
                    prior = self._connection.execute(
                        "SELECT candidate_id FROM champion_versions WHERE version_id = ?",
                        (previous_version_id,),
                    ).fetchone()
                    if prior is not None and prior["candidate_id"] == candidate.candidate_id:
                        raise ValueError("candidate is already the active champion")

                window_start = (occurred - timedelta(days=30)).isoformat().replace("+00:00", "Z")
                count = self._connection.execute(
                    "SELECT COUNT(*) FROM champion_events WHERE market_id = ? AND event_type = 'promotion' AND occurred_at_utc >= ?",
                    (candidate.market_id, window_start),
                ).fetchone()[0]
                if count >= authorization.max_promotions_per_30_days:
                    raise PermissionError("30-day automatic promotion limit has been reached")
                last = self._connection.execute(
                    "SELECT occurred_at_utc FROM champion_events WHERE market_id = ? AND event_type = 'promotion' ORDER BY occurred_at_utc DESC LIMIT 1",
                    (candidate.market_id,),
                ).fetchone()
                if last is not None:
                    last_at = datetime.fromisoformat(last["occurred_at_utc"].replace("Z", "+00:00"))
                    if occurred - last_at < timedelta(hours=authorization.minimum_hours_between_promotions):
                        raise PermissionError("minimum interval between automatic promotions has not elapsed")

                self._connection.execute(
                    "INSERT OR IGNORE INTO champion_versions VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (version_id, candidate.market_id, candidate.candidate_id,
                     candidate.strategy_family, candidate_json, artifact_fingerprint,
                     occurred.isoformat().replace("+00:00", "Z")),
                )
                event_payload = {
                    "market_id": candidate.market_id,
                    "event_type": "promotion",
                    "previous_version_id": previous_version_id,
                    "new_version_id": version_id,
                    "authorization_id": authorization_id,
                    "assessment_fingerprint": assessment_fingerprint,
                    "actor": authorization.actor,
                    "note": "pre-authorized evidence-gated champion promotion",
                    "occurred_at_utc": occurred.isoformat().replace("+00:00", "Z"),
                }
                event_id = self._event_id(event_payload)
                self._connection.execute(
                    "INSERT INTO champion_events VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (event_id, candidate.market_id, "promotion", previous_version_id,
                     version_id, authorization_id, assessment_fingerprint, authorization.actor,
                     event_payload["note"], event_payload["occurred_at_utc"]),
                )
                self._connection.execute(
                    "INSERT INTO champions(market_id, version_id, promoted_at_utc) VALUES (?, ?, ?) "
                    "ON CONFLICT(market_id) DO UPDATE SET version_id=excluded.version_id, promoted_at_utc=excluded.promoted_at_utc",
                    (candidate.market_id, version_id, event_payload["occurred_at_utc"]),
                )
                self._connection.execute("COMMIT")
                return {
                    "event_id": event_id,
                    "market_id": candidate.market_id,
                    "candidate_id": candidate.candidate_id,
                    "artifact_fingerprint": artifact_fingerprint,
                    "previous_version_id": previous_version_id,
                    "version_id": version_id,
                    "status": "champion_registered_not_deployed",
                    "deployment_authorized": False,
                }
            except Exception:
                self._connection.execute("ROLLBACK")
                raise

    def rollback(
        self,
        market_id: str,
        *,
        authorization_id: str,
        occurred_at_utc: datetime,
        reason: str,
        expected_current_candidate_id: str,
    ) -> dict:
        """Restore the prior champion snapshot under the same bounded authorization."""
        if not isinstance(market_id, str) or not market_id.strip():
            raise ValueError("market_id must be non-empty")
        if not isinstance(reason, str) or not reason.strip():
            raise ValueError("rollback reason must be non-empty")
        occurred = _utc(occurred_at_utc, "occurred_at_utc")
        with self._lock:
            self._connection.execute("BEGIN IMMEDIATE")
            try:
                authorization = self._authorization_locked(authorization_id, occurred)
                if not authorization.allow_automatic_rollback:
                    raise PermissionError("automatic rollback is not authorized")
                if market_id not in authorization.allowed_market_ids:
                    raise PermissionError("market is outside the pre-authorized market allowlist")
                current = self._connection.execute(
                    "SELECT version_id FROM champions WHERE market_id = ?", (market_id,)
                ).fetchone()
                if current is None:
                    raise KeyError(f"no active champion for market: {market_id}")
                current_version_id = current["version_id"]
                current_version = self._connection.execute(
                    "SELECT candidate_id FROM champion_versions WHERE version_id = ?",
                    (current_version_id,),
                ).fetchone()
                if current_version["candidate_id"] != expected_current_candidate_id:
                    raise ValueError("active champion changed since rollback trigger was evaluated")
                prior_event = self._connection.execute(
                    "SELECT previous_version_id, authorization_id FROM champion_events "
                    "WHERE market_id = ? AND new_version_id = ? AND event_type = 'promotion' "
                    "ORDER BY occurred_at_utc DESC LIMIT 1",
                    (market_id, current_version_id),
                ).fetchone()
                if prior_event is None or prior_event["previous_version_id"] is None:
                    raise ValueError("no prior champion snapshot is available for rollback")
                previous_version_id = prior_event["previous_version_id"]
                previous_version = self._connection.execute(
                    "SELECT candidate_id, artifact_fingerprint FROM champion_versions WHERE version_id = ?",
                    (previous_version_id,),
                ).fetchone()
                if previous_version is None:
                    raise ValueError("prior champion snapshot is missing")
                assessment_fingerprint = "sha256:" + hashlib.sha256(
                    json.dumps({"reason": reason, "current": current_version_id,
                                "restore": previous_version_id}, sort_keys=True,
                               separators=(",", ":")).encode("utf-8")
                ).hexdigest()
                payload = {
                    "market_id": market_id,
                    "event_type": "rollback",
                    "previous_version_id": current_version_id,
                    "new_version_id": previous_version_id,
                    "authorization_id": authorization_id,
                    "assessment_fingerprint": assessment_fingerprint,
                    "actor": authorization.actor,
                    "note": reason.strip(),
                    "occurred_at_utc": occurred.isoformat().replace("+00:00", "Z"),
                }
                event_id = self._event_id(payload)
                self._connection.execute(
                    "INSERT INTO champion_events VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (event_id, market_id, "rollback", current_version_id,
                     previous_version_id, authorization_id, assessment_fingerprint,
                     authorization.actor, reason.strip(), payload["occurred_at_utc"]),
                )
                self._connection.execute(
                    "UPDATE champions SET version_id = ?, promoted_at_utc = ? WHERE market_id = ?",
                    (previous_version_id, payload["occurred_at_utc"], market_id),
                )
                self._connection.execute("COMMIT")
                return {
                    "event_id": event_id,
                    "market_id": market_id,
                    "restored_candidate_id": previous_version["candidate_id"],
                    "artifact_fingerprint": previous_version["artifact_fingerprint"],
                    "status": "champion_rollback_registered_not_deployed",
                    "deployment_authorized": False,
                }
            except Exception:
                self._connection.execute("ROLLBACK")
                raise

    def get_champion(self, market_id: str) -> dict | None:
        with self._lock:
            row = self._connection.execute(
                "SELECT c.market_id, c.promoted_at_utc, v.version_id, v.candidate_id, "
                "v.strategy_family, v.candidate_json, v.artifact_fingerprint "
                "FROM champions c JOIN champion_versions v ON v.version_id = c.version_id "
                "WHERE c.market_id = ?", (market_id,),
            ).fetchone()
        if row is None:
            return None
        return {
            "market_id": row["market_id"],
            "promoted_at_utc": row["promoted_at_utc"],
            "version_id": row["version_id"],
            "candidate_id": row["candidate_id"],
            "strategy_family": row["strategy_family"],
            "candidate": json.loads(row["candidate_json"]),
            "artifact_fingerprint": row["artifact_fingerprint"],
            "status": "champion_registered_not_deployed",
        }

    def get_previous_champion(self, market_id: str) -> dict | None:
        """Return the full immutable version immediately preceding the active transition."""
        if not isinstance(market_id, str) or not market_id.strip():
            raise ValueError("market_id must be non-empty")
        with self._lock:
            current = self._connection.execute(
                "SELECT version_id FROM champions WHERE market_id = ?", (market_id.strip(),)
            ).fetchone()
            if current is None:
                return None
            event = self._connection.execute(
                "SELECT previous_version_id FROM champion_events "
                "WHERE market_id = ? AND new_version_id = ? "
                "ORDER BY occurred_at_utc DESC, event_id DESC LIMIT 1",
                (market_id.strip(), current["version_id"]),
            ).fetchone()
            if event is None or event["previous_version_id"] is None:
                return None
            previous = self._connection.execute(
                "SELECT version_id, market_id, candidate_id, strategy_family, candidate_json, "
                "artifact_fingerprint, created_at_utc FROM champion_versions WHERE version_id = ?",
                (event["previous_version_id"],),
            ).fetchone()
        if previous is None:
            return None
        return {
            "version_id": previous["version_id"],
            "market_id": previous["market_id"],
            "candidate_id": previous["candidate_id"],
            "strategy_family": previous["strategy_family"],
            "candidate": json.loads(previous["candidate_json"]),
            "artifact_fingerprint": previous["artifact_fingerprint"],
            "created_at_utc": previous["created_at_utc"],
            "status": "previous_champion_registered_not_deployed",
        }

    def get_previous_champion_candidate(self, market_id: str) -> str | None:
        """Return the candidate ID for the version immediately preceding the active transition."""
        previous = self.get_previous_champion(market_id)
        return previous["candidate_id"] if previous is not None else None

    def list_events(self, market_id: str) -> list[dict]:
        with self._lock:
            rows = self._connection.execute(
                "SELECT * FROM champion_events WHERE market_id = ? ORDER BY occurred_at_utc, event_id",
                (market_id,),
            ).fetchall()
        return [dict(row) for row in rows]

"""Consecutive-window champion health monitoring and rollback trigger."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import sqlite3
import threading

from omegaplus_engine.strategy.champion import ChampionRegistry


def _utc(value: datetime, name: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name} must be timezone-aware")
    return value.astimezone(timezone.utc)


def _fingerprint(value: str) -> str:
    if not isinstance(value, str) or not value.startswith("sha256:") or len(value) != 71:
        raise ValueError("evidence_fingerprint must be a SHA-256 fingerprint")
    try:
        int(value[7:], 16)
    except ValueError as exc:
        raise ValueError("evidence_fingerprint must be a SHA-256 fingerprint") from exc
    return value


@dataclass(frozen=True, slots=True)
class ChampionHealthPolicy:
    minimum_settled_samples: int = 100
    consecutive_degraded_windows: int = 2
    maximum_brier_degradation: float = 0.02
    maximum_log_loss_degradation: float = 0.02
    maximum_expected_calibration_error: float = 0.10
    maximum_calibration_error: float = 0.20

    def __post_init__(self) -> None:
        for name in ("minimum_settled_samples", "consecutive_degraded_windows"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                raise ValueError(f"{name} must be a positive integer")
        for name in (
            "maximum_brier_degradation", "maximum_log_loss_degradation",
            "maximum_expected_calibration_error", "maximum_calibration_error",
        ):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
                raise ValueError(f"{name} must be finite and non-negative")
        if self.maximum_expected_calibration_error > 1 or self.maximum_calibration_error > 1:
            raise ValueError("calibration thresholds must be within [0, 1]")


@dataclass(frozen=True, slots=True)
class ChampionHealthWindow:
    market_id: str
    candidate_id: str
    benchmark_candidate_id: str
    window_id: str
    window_start_utc: datetime
    window_end_utc: datetime
    sample_size: int
    brier_degradation_ci_lower: float
    log_loss_degradation_ci_lower: float
    expected_calibration_error: float
    maximum_calibration_error: float
    evidence_fingerprint: str

    def __post_init__(self) -> None:
        for name in ("market_id", "candidate_id", "benchmark_candidate_id", "window_id"):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{name} must be non-empty")
        start = _utc(self.window_start_utc, "window_start_utc")
        end = _utc(self.window_end_utc, "window_end_utc")
        if end <= start:
            raise ValueError("health window must have positive duration")
        object.__setattr__(self, "window_start_utc", start)
        object.__setattr__(self, "window_end_utc", end)
        if isinstance(self.sample_size, bool) or not isinstance(self.sample_size, int) or self.sample_size < 1:
            raise ValueError("sample_size must be a positive integer")
        for name in ("brier_degradation_ci_lower", "log_loss_degradation_ci_lower"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
                raise ValueError(f"{name} must be finite")
        for name in ("expected_calibration_error", "maximum_calibration_error"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not 0 <= value <= 1:
                raise ValueError(f"{name} must be within [0, 1]")
        _fingerprint(self.evidence_fingerprint)

    def to_dict(self) -> dict:
        return {
            "market_id": self.market_id,
            "candidate_id": self.candidate_id,
            "benchmark_candidate_id": self.benchmark_candidate_id,
            "window_id": self.window_id,
            "window_start_utc": self.window_start_utc.isoformat().replace("+00:00", "Z"),
            "window_end_utc": self.window_end_utc.isoformat().replace("+00:00", "Z"),
            "sample_size": self.sample_size,
            "brier_degradation_ci_lower": self.brier_degradation_ci_lower,
            "log_loss_degradation_ci_lower": self.log_loss_degradation_ci_lower,
            "expected_calibration_error": self.expected_calibration_error,
            "maximum_calibration_error": self.maximum_calibration_error,
            "evidence_fingerprint": self.evidence_fingerprint,
        }


class ChampionHealthMonitor:
    """Append-only window ledger that can trigger rollback after repeated degradation."""

    def __init__(self, database: str | Path = ":memory:") -> None:
        self._connection = sqlite3.connect(str(database), check_same_thread=False, isolation_level=None)
        self._connection.row_factory = sqlite3.Row
        self._lock = threading.RLock()
        self._connection.executescript("""
            CREATE TABLE IF NOT EXISTS champion_health_windows (
                market_id TEXT NOT NULL,
                window_id TEXT NOT NULL,
                candidate_id TEXT NOT NULL,
                benchmark_candidate_id TEXT NOT NULL,
                window_start_utc TEXT NOT NULL,
                window_end_utc TEXT NOT NULL,
                sample_size INTEGER NOT NULL,
                evidence_json TEXT NOT NULL,
                evidence_fingerprint TEXT NOT NULL,
                decision_status TEXT NOT NULL,
                degradation_streak INTEGER NOT NULL,
                action_json TEXT NOT NULL,
                recorded_at_utc TEXT NOT NULL,
                PRIMARY KEY(market_id, window_id)
            );
            CREATE INDEX IF NOT EXISTS idx_champion_health_order
                ON champion_health_windows(market_id, candidate_id, window_end_utc);
            CREATE TRIGGER IF NOT EXISTS champion_health_windows_no_update
                BEFORE UPDATE ON champion_health_windows
                BEGIN SELECT RAISE(ABORT, 'champion health windows are immutable'); END;
            CREATE TRIGGER IF NOT EXISTS champion_health_windows_no_delete
                BEFORE DELETE ON champion_health_windows
                BEGIN SELECT RAISE(ABORT, 'champion health windows are immutable'); END;
        """)

    def close(self) -> None:
        with self._lock:
            self._connection.close()

    def evaluate_window(
        self,
        registry: ChampionRegistry,
        evidence: ChampionHealthWindow,
        *,
        authorization_id: str,
        recorded_at_utc: datetime,
        policy: ChampionHealthPolicy = ChampionHealthPolicy(),
    ) -> dict:
        if not isinstance(registry, ChampionRegistry):
            raise ValueError("registry must be a ChampionRegistry")
        if not isinstance(evidence, ChampionHealthWindow):
            raise ValueError("evidence must be a ChampionHealthWindow")
        if not isinstance(policy, ChampionHealthPolicy):
            raise ValueError("policy must be a ChampionHealthPolicy")
        recorded = _utc(recorded_at_utc, "recorded_at_utc")
        if recorded < evidence.window_end_utc:
            raise ValueError("health evidence cannot be evaluated before its window ends")
        encoded_evidence = json.dumps(evidence.to_dict(), sort_keys=True, separators=(",", ":"), allow_nan=False)
        with self._lock:
            self._connection.execute("BEGIN IMMEDIATE")
            try:
                existing = self._connection.execute(
                    "SELECT * FROM champion_health_windows WHERE market_id = ? AND window_id = ?",
                    (evidence.market_id, evidence.window_id),
                ).fetchone()
                if existing is not None:
                    if existing["evidence_json"] != encoded_evidence:
                        raise ValueError("window_id already exists with conflicting health evidence")
                    self._connection.execute("COMMIT")
                    return self._row_to_dict(existing)

                champion = registry.get_champion(evidence.market_id)
                if champion is None:
                    raise LookupError("no active champion exists for health assessment")
                if champion["candidate_id"] != evidence.candidate_id:
                    raise ValueError("health evidence candidate is not the active champion")
                previous_candidate_id = registry.get_previous_champion_candidate(evidence.market_id)
                if previous_candidate_id is None:
                    raise ValueError("health monitoring requires a previous champion benchmark")
                if previous_candidate_id != evidence.benchmark_candidate_id:
                    raise ValueError("health evidence benchmark is not the previous champion")
                promoted_at = datetime.fromisoformat(champion["promoted_at_utc"].replace("Z", "+00:00"))
                if evidence.window_start_utc < promoted_at.astimezone(timezone.utc):
                    raise ValueError("health window cannot begin before current champion activation")

                last = self._connection.execute(
                    "SELECT window_end_utc, decision_status, degradation_streak "
                    "FROM champion_health_windows WHERE market_id = ? AND candidate_id = ? "
                    "ORDER BY window_end_utc DESC LIMIT 1",
                    (evidence.market_id, evidence.candidate_id),
                ).fetchone()
                if last is not None:
                    last_end = datetime.fromisoformat(last["window_end_utc"].replace("Z", "+00:00"))
                    if evidence.window_start_utc < last_end.astimezone(timezone.utc):
                        raise ValueError("health windows must be chronological and non-overlapping")

                if evidence.sample_size < policy.minimum_settled_samples:
                    status = "insufficient_evidence"
                    streak = 0
                else:
                    degraded = (
                        evidence.brier_degradation_ci_lower > policy.maximum_brier_degradation
                        and evidence.log_loss_degradation_ci_lower > policy.maximum_log_loss_degradation
                    ) or (
                        evidence.expected_calibration_error > policy.maximum_expected_calibration_error
                        and evidence.maximum_calibration_error > policy.maximum_calibration_error
                    )
                    if degraded:
                        previous_streak = last["degradation_streak"] if last and last["decision_status"] in {
                            "degradation_detected", "rollback_blocked"
                        } else 0
                        streak = previous_streak + 1
                        status = "degradation_detected"
                    else:
                        streak = 0
                        status = "healthy"

                action = {"action": "none"}
                if status == "degradation_detected" and streak >= policy.consecutive_degraded_windows:
                    try:
                        rollback = registry.rollback(
                            evidence.market_id,
                            authorization_id=authorization_id,
                            occurred_at_utc=recorded,
                            reason=(
                                f"Automatic rollback after {streak} consecutive degraded health windows; "
                                f"latest window={evidence.window_id}, evidence={evidence.evidence_fingerprint}."
                            ),
                            expected_current_candidate_id=evidence.candidate_id,
                        )
                        status = "rollback_triggered"
                        action = {"action": "rollback", "result": rollback}
                    except (PermissionError, ValueError, KeyError) as exc:
                        status = "rollback_blocked"
                        action = {"action": "rollback_blocked", "reason": str(exc)}

                row = {
                    "market_id": evidence.market_id,
                    "window_id": evidence.window_id,
                    "candidate_id": evidence.candidate_id,
                    "benchmark_candidate_id": evidence.benchmark_candidate_id,
                    "window_start_utc": evidence.window_start_utc.isoformat().replace("+00:00", "Z"),
                    "window_end_utc": evidence.window_end_utc.isoformat().replace("+00:00", "Z"),
                    "sample_size": evidence.sample_size,
                    "evidence_json": encoded_evidence,
                    "evidence_fingerprint": evidence.evidence_fingerprint,
                    "decision_status": status,
                    "degradation_streak": streak,
                    "action_json": json.dumps(action, sort_keys=True, separators=(",", ":"), allow_nan=False),
                    "recorded_at_utc": recorded.isoformat().replace("+00:00", "Z"),
                }
                self._connection.execute(
                    "INSERT INTO champion_health_windows VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    tuple(row.values()),
                )
                self._connection.execute("COMMIT")
                return {
                    **{key: value for key, value in row.items() if key not in {"evidence_json", "action_json"}},
                    "action": action,
                }
            except Exception:
                self._connection.execute("ROLLBACK")
                raise

    @staticmethod
    def _row_to_dict(row: sqlite3.Row) -> dict:
        return {
            "market_id": row["market_id"],
            "window_id": row["window_id"],
            "candidate_id": row["candidate_id"],
            "benchmark_candidate_id": row["benchmark_candidate_id"],
            "window_start_utc": row["window_start_utc"],
            "window_end_utc": row["window_end_utc"],
            "sample_size": row["sample_size"],
            "decision_status": row["decision_status"],
            "degradation_streak": row["degradation_streak"],
            "evidence_fingerprint": row["evidence_fingerprint"],
            "action": json.loads(row["action_json"]),
            "recorded_at_utc": row["recorded_at_utc"],
        }

    def list_windows(self, market_id: str) -> list[dict]:
        with self._lock:
            rows = self._connection.execute(
                "SELECT * FROM champion_health_windows WHERE market_id = ? ORDER BY window_end_utc, window_id",
                (market_id,),
            ).fetchall()
        return [self._row_to_dict(row) for row in rows]

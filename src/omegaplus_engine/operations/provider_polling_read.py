"""Read-only view of durable provider polling leases and scheduler state.

Lease state is not a worker-process heartbeat or a provider-health guarantee.
"""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import sqlite3
import threading


def _utc(value: datetime, field: str) -> datetime:
    if not isinstance(value, datetime):
        raise TypeError(f"{field} must be a datetime")
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    return value.astimezone(timezone.utc)


def _parse_stamp(value: str | None, field: str) -> datetime | None:
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a non-empty timestamp when supplied")
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return _utc(parsed, field)


def _age_seconds(value: str | None, *, now: datetime, field: str) -> int | None:
    stamp = _parse_stamp(value, field)
    if stamp is None:
        return None
    return int((now - stamp).total_seconds())


class ProviderPollingReadStore:
    """Read scheduler state without exposing lease tokens or mutating SQLite."""

    _STATE_COLUMNS = frozenset({
        "provider_id", "interval_seconds", "next_poll_at", "lease_until",
        "consecutive_failures", "last_attempt_at", "last_success_at",
        "last_error", "updated_at", "quarantined_at", "quarantine_reason",
    })
    _EVENT_COLUMNS = frozenset({
        "event_id", "provider_id", "event_type", "reason_code", "actor", "occurred_at",
    })

    def __init__(self, database: str | Path):
        if str(database) == ":memory:":
            raise ValueError("read-only polling view requires an existing file-backed database")
        path = Path(database).expanduser().resolve()
        if not path.is_file():
            raise FileNotFoundError(f"provider polling database does not exist: {path}")
        self._db = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._lock = threading.RLock()
        try:
            state_columns = {
                row["name"] for row in self._db.execute("PRAGMA table_info(provider_poll_state)")
            }
            event_columns = {
                row["name"] for row in self._db.execute("PRAGMA table_info(provider_poll_events)")
            }
            if not self._STATE_COLUMNS.issubset(state_columns):
                raise sqlite3.OperationalError("provider_poll_state schema is incompatible")
            if not self._EVENT_COLUMNS.issubset(event_columns):
                raise sqlite3.OperationalError("provider_poll_events schema is incompatible")
        except Exception:
            self._db.close()
            raise

    def close(self) -> None:
        with self._lock:
            self._db.close()

    @staticmethod
    def _row(row: sqlite3.Row, *, now: datetime) -> dict[str, object]:
        lease_until = _parse_stamp(row["lease_until"], "lease_until")
        next_poll = _parse_stamp(row["next_poll_at"], "next_poll_at")
        quarantined = _parse_stamp(row["quarantined_at"], "quarantined_at")
        last_attempt = _parse_stamp(row["last_attempt_at"], "last_attempt_at")
        last_success = _parse_stamp(row["last_success_at"], "last_success_at")
        if quarantined is not None:
            lease_state = "quarantined"
            schedule_state = "blocked"
        elif lease_until is not None and lease_until > now:
            lease_state = "lease_active"
            schedule_state = "in_progress"
        elif lease_until is not None:
            lease_state = "lease_expired"
            schedule_state = "due" if next_poll is not None and next_poll <= now else "scheduled"
        else:
            lease_state = "unleased"
            schedule_state = "due" if next_poll is not None and next_poll <= now else "scheduled"
        return {
            "provider_id": row["provider_id"],
            "interval_seconds": row["interval_seconds"],
            "next_poll_at_utc": next_poll.isoformat().replace("+00:00", "Z") if next_poll else None,
            "lease_until_utc": lease_until.isoformat().replace("+00:00", "Z") if lease_until else None,
            "lease_state": lease_state,
            "schedule_state": schedule_state,
            "consecutive_failures": row["consecutive_failures"],
            "last_attempt_at_utc": last_attempt.isoformat().replace("+00:00", "Z") if last_attempt else None,
            "last_attempt_age_seconds": _age_seconds(row["last_attempt_at"], now=now, field="last_attempt_at"),
            "last_success_at_utc": last_success.isoformat().replace("+00:00", "Z") if last_success else None,
            "last_success_age_seconds": _age_seconds(row["last_success_at"], now=now, field="last_success_at"),
            "last_error_code": row["last_error"],
            "updated_at_utc": row["updated_at"],
            "quarantined_at_utc": quarantined.isoformat().replace("+00:00", "Z") if quarantined else None,
            "quarantine_reason_code": row["quarantine_reason"],
            "event_count": row["event_count"],
            "last_event_type": row["last_event_type"],
            "last_event_at_utc": row["last_event_at"],
        }

    def snapshot(
        self, *, provider_id: str | None = None, limit: int = 100,
        offset: int = 0, as_of_utc: datetime | None = None,
    ) -> dict[str, object]:
        if provider_id is not None and (
            not isinstance(provider_id, str) or not provider_id.strip()
        ):
            raise ValueError("provider_id must be a non-empty string when supplied")
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 200:
            raise ValueError("limit must be an integer from 1 to 200")
        if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
            raise ValueError("offset must be a non-negative integer")
        now = _utc(as_of_utc or datetime.now(timezone.utc), "as_of_utc")
        where = " WHERE p.provider_id=?" if provider_id is not None else ""
        params = (provider_id,) if provider_id is not None else ()
        query = """
            SELECT p.*,
                COALESCE(e.event_count, 0) AS event_count,
                e.last_event_type,
                e.last_event_at
            FROM provider_poll_state p
            LEFT JOIN (
                SELECT provider_id, COUNT(*) AS event_count,
                    (SELECT event_type FROM provider_poll_events e2
                     WHERE e2.provider_id=e1.provider_id
                     ORDER BY event_id DESC LIMIT 1) AS last_event_type,
                    MAX(occurred_at) AS last_event_at
                FROM provider_poll_events e1
                GROUP BY provider_id
            ) e ON e.provider_id=p.provider_id
        """
        with self._lock:
            total = int(self._db.execute(
                "SELECT COUNT(*) FROM provider_poll_state p" + where, params
            ).fetchone()[0])
            rows = self._db.execute(
                query + where + " ORDER BY p.provider_id LIMIT ? OFFSET ?",
                (*params, limit, offset),
            ).fetchall()
        items = [self._row(row, now=now) for row in rows]
        lease_counts: dict[str, int] = {}
        schedule_counts: dict[str, int] = {}
        for item in items:
            lease_counts[str(item["lease_state"])] = lease_counts.get(str(item["lease_state"]), 0) + 1
            schedule_counts[str(item["schedule_state"])] = schedule_counts.get(str(item["schedule_state"]), 0) + 1
        return {
            "total": total,
            "returned": len(items),
            "limit": limit,
            "offset": offset,
            "as_of_utc": now.isoformat().replace("+00:00", "Z"),
            "lease_state_counts_this_page": lease_counts,
            "schedule_state_counts_this_page": schedule_counts,
            "items": items,
            "interpretation": "provider_poll_lease_and_scheduler_state_not_worker_process_liveness_or_provider_health",
        }

"""Read-only projection of persisted result-poll evidence."""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any


_REQUIRED_COLUMNS = {
    "poll_id", "logical_attempt_key", "provider_id", "provider_fixture_id", "canonical_fixture_id",
    "request_started_at_utc", "response_received_at_utc",
    "ledger_append_started_at_utc", "transport_elapsed_ns", "source_endpoint",
    "http_status", "raw_payload_sha256", "result_state", "provenance_json",
    "collection_kind", "error_code",
}
_SAFE_PROVENANCE_KEYS = frozenset({
    "adapter", "transport", "discovery_snapshot_id",
    "fixture_observation_id", "observation_fingerprint",
})
_MAX_PROVENANCE_VALUE_LENGTH = 256
_MAX_PROVENANCE_JSON_BYTES = 2048

_FILTERS = {
    "provider_id": "provider_id",
    "provider_fixture_id": "provider_fixture_id",
    "canonical_fixture_id": "canonical_fixture_id",
    "result_state": "result_state",
    "collection_kind": "collection_kind",
}


class ResultPollReadStore:
    """Open an existing result-poll ledger without schema creation or writes."""

    def __init__(self, database: str | Path) -> None:
        if str(database) == ":memory:":
            raise ValueError("read-only result-poll access requires an existing file database")
        path = Path(database).expanduser().resolve()
        if not path.is_file():
            raise FileNotFoundError(f"result-poll database does not exist: {path}")
        self._db = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=5)
        self._db.row_factory = sqlite3.Row
        columns = {
            row["name"] for row in self._db.execute("PRAGMA table_info(result_poll_attempts)")
        }
        missing = sorted(_REQUIRED_COLUMNS - columns)
        if missing:
            self._db.close()
            raise sqlite3.OperationalError(
                "result-poll schema is incompatible; missing columns: " + ", ".join(missing)
            )

    def close(self) -> None:
        self._db.close()

    def snapshot(
        self, *, provider_id: str | None = None,
        provider_fixture_id: str | None = None,
        canonical_fixture_id: str | None = None,
        result_state: str | None = None,
        collection_kind: str | None = None,
        limit: int = 50, offset: int = 0,
    ) -> dict[str, Any]:
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 200:
            raise ValueError("limit must be an integer between 1 and 200")
        if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
            raise ValueError("offset must be a non-negative integer")
        filters = {
            "provider_id": provider_id,
            "provider_fixture_id": provider_fixture_id,
            "canonical_fixture_id": canonical_fixture_id,
            "result_state": result_state,
            "collection_kind": collection_kind,
        }
        clauses, values = [], []
        for key, column in _FILTERS.items():
            value = filters[key]
            if value is not None:
                if not isinstance(value, str) or not value.strip():
                    raise ValueError(f"{key} must be a non-empty string")
                clauses.append(f"{column} = ?")
                values.append(value)
        if collection_kind is not None and collection_kind not in {
            "prospective", "historical_backfill"
        }:
            raise ValueError("unsupported collection_kind")
        if result_state is not None and result_state not in {
            "not_settled", "completed", "corrected", "postponed",
            "abandoned", "unknown", "poll_error",
        }:
            raise ValueError("unsupported result_state")
        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        total = self._db.execute(
            "SELECT COUNT(*) FROM result_poll_attempts" + where, values
        ).fetchone()[0]
        state_rows = self._db.execute(
            "SELECT result_state, COUNT(*) AS n FROM result_poll_attempts"
            + where + " GROUP BY result_state ORDER BY result_state", values
        ).fetchall()
        rows = self._db.execute(
            """SELECT poll_id, logical_attempt_key, provider_id, provider_fixture_id,
                      canonical_fixture_id, request_started_at_utc,
                      response_received_at_utc, ledger_append_started_at_utc,
                      transport_elapsed_ns, source_endpoint, http_status,
                      raw_payload_sha256, result_state, provenance_json,
                      collection_kind, error_code
               FROM result_poll_attempts""" + where +
            " ORDER BY response_received_at_utc, ledger_append_started_at_utc, poll_id"
            " LIMIT ? OFFSET ?",
            [*values, limit, offset],
        ).fetchall()
        items = []
        for row in rows:
            item = dict(row)
            try:
                provenance_raw = item.pop("provenance_json")
                if not isinstance(provenance_raw, str) or len(provenance_raw.encode("utf-8")) > _MAX_PROVENANCE_JSON_BYTES:
                    raise ValueError("provenance metadata exceeds the read-model size limit")
                provenance = json.loads(provenance_raw)
                if (
                    not isinstance(provenance, dict)
                    or set(provenance) - _SAFE_PROVENANCE_KEYS
                    or any(
                        not isinstance(key, str)
                        or not isinstance(value, str)
                        or not value
                        or len(value) > _MAX_PROVENANCE_VALUE_LENGTH
                        for key, value in provenance.items()
                    )
                ):
                    raise ValueError("provenance metadata violates the read-model allowlist")
            except (TypeError, ValueError, UnicodeError, json.JSONDecodeError):
                item.pop("provenance_json", None)
                item["provenance"] = None
                item["provenance_valid"] = False
            else:
                item["provenance"] = provenance
                item["provenance_valid"] = True
            items.append(item)
        result: dict[str, Any] = {
            "items": items,
            "total": total,
            "returned": len(items),
            "limit": limit,
            "offset": offset,
            "state_counts": {row["result_state"]: row["n"] for row in state_rows},
            "evidence_interpretation": (
                "Poll receipt times are local observations. They do not establish "
                "provider publication time or historical point-in-time eligibility."
            ),
        }
        if provider_id is not None and provider_fixture_id is not None:
            result["availability_interval"] = self._availability_interval(
                provider_id, provider_fixture_id
            )
        return result

    def get_attempt(self, poll_id: str) -> dict[str, Any] | None:
        """Return a minimal, payload-free record for an exact evidence reference."""
        if not isinstance(poll_id, str) or not poll_id.strip() or len(poll_id) > 256:
            raise ValueError("poll_id must be a non-empty string of at most 256 characters")
        row = self._db.execute(
            """SELECT poll_id, provider_id, provider_fixture_id, canonical_fixture_id,
                      request_started_at_utc, response_received_at_utc, result_state,
                      collection_kind, http_status, raw_payload_sha256
               FROM result_poll_attempts WHERE poll_id=?""",
            (poll_id,),
        ).fetchone()
        return dict(row) if row is not None else None

    def _availability_interval(self, provider_id: str, fixture_id: str) -> dict[str, Any]:
        rows = self._db.execute(
            """SELECT response_received_at_utc, result_state
               FROM result_poll_attempts
               WHERE provider_id=? AND provider_fixture_id=?
                 AND collection_kind='prospective'
               ORDER BY response_received_at_utc, ledger_append_started_at_utc, poll_id""",
            (provider_id, fixture_id),
        ).fetchall()
        last_unsettled = None
        first_completed = None
        for row in rows:
            if row["result_state"] == "not_settled" and first_completed is None:
                last_unsettled = row["response_received_at_utc"]
            elif row["result_state"] == "completed" and first_completed is None:
                first_completed = row["response_received_at_utc"]
        seconds = None
        if last_unsettled and first_completed:
            before = datetime.fromisoformat(last_unsettled)
            after = datetime.fromisoformat(first_completed)
            seconds = max(0.0, (after - before).total_seconds())
        return {
            "last_not_settled_observed_at_utc": last_unsettled,
            "first_completed_observed_at_utc": first_completed,
            "interval_seconds": seconds,
            "first_completed_is_upper_bound": True,
            "interpretation": "Observed interval only; not provider publication time.",
        }

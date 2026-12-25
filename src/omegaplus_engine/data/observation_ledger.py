"""Append-only, point-in-time observations for prospective provider capture.

This ledger records what this pipeline actually observed and when. It does not
infer historical availability from provider update timestamps or bulk archives.
Raw response bytes are retained exactly and identified by SHA-256.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
from contextlib import nullcontext
from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
from pathlib import Path

from .provider_authorization import ProviderAuthorization
from urllib.parse import parse_qsl, urlparse


_SCHEMA = """
CREATE TABLE IF NOT EXISTS provider_observations (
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
    response_status INTEGER,
    response_headers_json TEXT NOT NULL DEFAULT '{}',
    approval_reference TEXT,
    rights_review_reference TEXT,
    authorization_valid_from_utc TEXT,
    authorization_valid_until_utc TEXT,
    terms_version TEXT,
    reviewer_id TEXT,
    reviewed_at_utc TEXT,
    authorization_fingerprint TEXT,
    approved_competitions_json TEXT,
    permitted_purposes_json TEXT,
    UNIQUE (source_name, source_record_id, observed_at_utc, payload_sha256)
);
CREATE INDEX IF NOT EXISTS idx_observation_record_time
    ON provider_observations(source_name, source_record_id, observed_at_utc);
CREATE TRIGGER IF NOT EXISTS provider_observations_no_update
BEFORE UPDATE ON provider_observations
BEGIN
    SELECT RAISE(ABORT, 'provider observations are append-only');
END;
CREATE TRIGGER IF NOT EXISTS provider_observations_no_delete
BEFORE DELETE ON provider_observations
BEGIN
    SELECT RAISE(ABORT, 'provider observations are append-only');
END;
"""


def _utc_iso(value: datetime, field: str) -> str:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be a timezone-aware datetime")
    return value.astimezone(timezone.utc).isoformat()


def _https_endpoint(value: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("source_endpoint must be an absolute HTTPS URL")
    parsed = urlparse(value)
    if parsed.scheme != "https" or not parsed.netloc or not parsed.hostname:
        raise ValueError("source_endpoint must be an absolute HTTPS URL")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("source_endpoint must not contain embedded credentials")
    if parsed.fragment:
        raise ValueError("source_endpoint must not contain a fragment")
    sensitive_query_keys = {
        "api_key", "apikey", "access_token", "auth", "authorization",
        "client_secret", "key", "password", "secret", "token",
    }
    if any(key.casefold() in sensitive_query_keys for key, _ in parse_qsl(parsed.query)):
        raise ValueError("source_endpoint query must not contain credentials or API keys")


class ObservationLedger:
    """SQLite ledger preserving every distinct observed provider payload."""

    def __init__(self, database: str | Path):
        self.database = str(database)
        with self._connect() as connection:
            connection.executescript(_SCHEMA)
            columns = {
                row["name"]
                for row in connection.execute("PRAGMA table_info(provider_observations)")
            }
            if "response_status" not in columns:
                connection.execute(
                    "ALTER TABLE provider_observations ADD COLUMN response_status INTEGER"
                )
            if "response_headers_json" not in columns:
                connection.execute(
                    "ALTER TABLE provider_observations "
                    "ADD COLUMN response_headers_json TEXT NOT NULL DEFAULT '{}'"
                )
            for column in (
                "approval_reference",
                "rights_review_reference",
                "authorization_valid_from_utc",
                "authorization_valid_until_utc",
                "terms_version", "reviewer_id", "reviewed_at_utc",
                "authorization_fingerprint", "approved_competitions_json",
                "permitted_purposes_json",
            ):
                if column not in columns:
                    connection.execute(
                        f"ALTER TABLE provider_observations ADD COLUMN {column} TEXT"
                    )

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.database)
        connection.row_factory = sqlite3.Row
        return connection

    def append_observation(
        self,
        *,
        source_name: str,
        source_record_id: str,
        observed_at_utc: datetime,
        collector_version: str,
        source_endpoint: str,
        raw_payload: bytes | str,
        provider_revision: str | None = None,
        result_state: str | None = None,
        kickoff_at_utc: datetime | None = None,
        response_status: int | None = None,
        response_headers: Mapping[str, str] | None = None,
        approval_reference: str | None = None,
        rights_review_reference: str | None = None,
        authorization_valid_from_utc: datetime | None = None,
        authorization_valid_until_utc: datetime | None = None,
        terms_version: str | None = None,
        reviewer_id: str | None = None,
        reviewed_at_utc: datetime | None = None,
        authorization_fingerprint: str | None = None,
        approved_competitions_json: str | None = None,
        permitted_purposes_json: str | None = None,
        _connection: sqlite3.Connection | None = None,
    ) -> int:
        """Append a captured response; identical retries are idempotent."""
        for value, field in (
            (source_name, "source_name"),
            (source_record_id, "source_record_id"),
            (collector_version, "collector_version"),
        ):
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{field} must be a non-empty string")
        _https_endpoint(source_endpoint)
        observed = _utc_iso(observed_at_utc, "observed_at_utc")
        kickoff = (
            _utc_iso(kickoff_at_utc, "kickoff_at_utc")
            if kickoff_at_utc is not None
            else None
        )
        if not isinstance(raw_payload, (bytes, str)):
            raise ValueError("raw_payload must be bytes or a string")
        payload = raw_payload.encode("utf-8") if isinstance(raw_payload, str) else raw_payload
        if not payload:
            raise ValueError("raw_payload cannot be empty")
        digest = hashlib.sha256(payload).hexdigest()
        if response_status is not None and (
            isinstance(response_status, bool) or not isinstance(response_status, int)
            or not 100 <= response_status <= 599
        ):
            raise ValueError("response_status must be an HTTP status integer from 100 to 599")
        for value, field in (
            (provider_revision, "provider_revision"),
            (result_state, "result_state"),
        ):
            if value is not None and (not isinstance(value, str) or not value.strip()):
                raise ValueError(f"{field} must be a non-empty string when supplied")
        allowed_headers = {
            "content-type", "date", "etag", "last-modified", "cache-control",
            "expires", "x-request-id", "x-provider-revision",
        }
        safe_headers: dict[str, str] = {}
        if response_headers is not None and not isinstance(response_headers, Mapping):
            raise ValueError("response_headers must be a mapping")
        for name, value in (response_headers or {}).items():
            if not isinstance(name, str):
                continue
            normalized = name.strip().lower()
            if normalized not in allowed_headers:
                continue
            if not isinstance(value, str) or "\r" in value or "\n" in value:
                raise ValueError("response header values must be single-line strings")
            safe_headers[normalized] = value
        headers_json = json.dumps(safe_headers, sort_keys=True, separators=(",", ":"))

        provenance_values = (
            approval_reference, rights_review_reference,
            authorization_valid_from_utc, authorization_valid_until_utc,
        )
        if any(value is not None for value in provenance_values):
            if not isinstance(approval_reference, str) or not approval_reference.strip():
                raise ValueError("approval_reference is required with authorization provenance")
            if not isinstance(rights_review_reference, str) or not rights_review_reference.strip():
                raise ValueError("rights_review_reference is required with authorization provenance")
            if authorization_valid_from_utc is None or authorization_valid_until_utc is None:
                raise ValueError("authorization validity bounds are required with authorization provenance")
        valid_from = (
            _utc_iso(authorization_valid_from_utc, "authorization_valid_from_utc")
            if authorization_valid_from_utc is not None else None
        )
        valid_until = (
            _utc_iso(authorization_valid_until_utc, "authorization_valid_until_utc")
            if authorization_valid_until_utc is not None else None
        )
        if valid_from is not None and valid_until is not None and valid_until <= valid_from:
            raise ValueError("authorization_valid_until_utc must be later than authorization_valid_from_utc")

        extended_provenance = (terms_version, reviewer_id, reviewed_at_utc, authorization_fingerprint, approved_competitions_json, permitted_purposes_json)
        if any(value is not None for value in extended_provenance):
            if not all(isinstance(value, str) and value.strip() for value in extended_provenance):
                raise ValueError("complete authorization scope and reviewer provenance are required")
            for field, value in (("reviewed_at_utc", reviewed_at_utc),):
                try:
                    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
                except ValueError as exc:
                    raise ValueError(f"{field} must be an ISO-8601 timestamp") from exc
                if parsed.tzinfo is None or parsed.utcoffset() is None:
                    raise ValueError(f"{field} must include a timezone")
            for field, value in (("approved_competitions_json", approved_competitions_json), ("permitted_purposes_json", permitted_purposes_json)):
                try:
                    parsed_scope = json.loads(value)
                except json.JSONDecodeError as exc:
                    raise ValueError(f"{field} must be valid JSON") from exc
                if (
                    not isinstance(parsed_scope, list)
                    or not parsed_scope
                    or any(
                        not isinstance(item, str)
                        or not item.strip()
                        or item != item.strip()
                        for item in parsed_scope
                    )
                    or parsed_scope != sorted(set(parsed_scope))
                ):
                    raise ValueError(f"{field} must be a non-empty sorted unique string array")

        # Any rights metadata must be complete and cryptographically self-consistent.
        # Partial provenance is not a weaker authorization state; it is an invalid record.
        provenance = {
            "source": source_name,
            "approval_reference": approval_reference,
            "rights_review_reference": rights_review_reference,
            "authorization_valid_from_utc": valid_from,
            "authorization_valid_until_utc": valid_until,
            "terms_version": terms_version,
            "reviewer_id": reviewer_id,
            "reviewed_at_utc": reviewed_at_utc,
            "authorization_fingerprint": authorization_fingerprint,
            "approved_competitions_json": approved_competitions_json,
            "permitted_purposes_json": permitted_purposes_json,
        }
        supplied_provenance = any(
            value is not None for key, value in provenance.items() if key != "source"
        )
        if supplied_provenance:
            missing = [key for key, value in provenance.items() if key != "source" and value is None]
            if missing:
                raise ValueError(
                    "authorization provenance must be complete; missing: " + ", ".join(missing)
                )
            from .authorization_provenance_audit import reconstruct_authorization_fingerprint
            expected_fingerprint = reconstruct_authorization_fingerprint(provenance)
            if authorization_fingerprint != expected_fingerprint:
                raise ValueError("authorization fingerprint does not match supplied provenance")

        connection_context = nullcontext(_connection) if _connection is not None else self._connect()
        with connection_context as connection:
            connection.execute(
                """
                INSERT OR IGNORE INTO provider_observations (
                    source_name, source_record_id, observed_at_utc,
                    collector_version, source_endpoint, provider_revision,
                    result_state, kickoff_at_utc, payload_sha256, raw_payload,
                    response_status, response_headers_json, approval_reference,
                    rights_review_reference, authorization_valid_from_utc,
                    authorization_valid_until_utc, terms_version, reviewer_id,
                    reviewed_at_utc, authorization_fingerprint,
                    approved_competitions_json, permitted_purposes_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    source_name, source_record_id, observed, collector_version,
                    source_endpoint, provider_revision, result_state, kickoff,
                    digest, sqlite3.Binary(payload), response_status, headers_json,
                    approval_reference, rights_review_reference, valid_from, valid_until,
                    terms_version, reviewer_id, reviewed_at_utc, authorization_fingerprint,
                    approved_competitions_json, permitted_purposes_json,
                ),
            )
            row = connection.execute(
                """
                SELECT observation_id, collector_version, source_endpoint,
                       provider_revision, result_state, kickoff_at_utc,
                       response_status, response_headers_json, approval_reference,
                       rights_review_reference, authorization_valid_from_utc,
                       authorization_valid_until_utc, terms_version, reviewer_id,
                       reviewed_at_utc, authorization_fingerprint,
                       approved_competitions_json, permitted_purposes_json
                FROM provider_observations
                WHERE source_name = ? AND source_record_id = ?
                  AND observed_at_utc = ? AND payload_sha256 = ?
                """,
                (source_name, source_record_id, observed, digest),
            ).fetchone()
            expected_metadata = (
                collector_version, source_endpoint, provider_revision, result_state,
                kickoff, response_status, headers_json, approval_reference,
                rights_review_reference, valid_from, valid_until,
                terms_version, reviewer_id, reviewed_at_utc, authorization_fingerprint,
                approved_competitions_json, permitted_purposes_json,
            )
            stored_metadata = (
                row["collector_version"], row["source_endpoint"], row["provider_revision"],
                row["result_state"], row["kickoff_at_utc"], row["response_status"],
                row["response_headers_json"], row["approval_reference"],
                row["rights_review_reference"], row["authorization_valid_from_utc"],
                row["authorization_valid_until_utc"], row["terms_version"], row["reviewer_id"],
                row["reviewed_at_utc"], row["authorization_fingerprint"],
                row["approved_competitions_json"], row["permitted_purposes_json"],
            )
            if stored_metadata != expected_metadata:
                raise ValueError(
                    "idempotent observation retry conflicts with stored observation metadata"
                )
        return int(row["observation_id"])


    def append_authorized_observation(
        self,
        *,
        authorization: ProviderAuthorization,
        competition: str,
        **observation,
    ) -> int:
        """Persist an observation only when collection and retention are authorized.

        The provider contract approval reference must match the reviewed rights
        record. Both collection and retention are checked at the observation
        time; model-training permission is deliberately not inferred here.
        """
        if not isinstance(authorization, ProviderAuthorization):
            raise PermissionError("explicit provider rights authorization is required")
        if not isinstance(competition, str) or not competition.strip():
            raise PermissionError("an explicitly authorized competition is required")
        source_name = observation.get("source_name")
        observed_at = observation.get("observed_at_utc")
        authorization.authorize(
            source_name=source_name,
            competition=competition,
            purpose="collection",
            at_utc=observed_at,
        )
        authorization.authorize(
            source_name=source_name,
            competition=competition,
            purpose="retention",
            at_utc=observed_at,
        )
        if observation.get("approval_reference") not in (None, authorization.approval_reference):
            raise PermissionError("observation approval reference conflicts with authorization")
        if observation.get("rights_review_reference") not in (None, authorization.rights_review_reference):
            raise PermissionError("observation rights review reference conflicts with authorization")
        observation.update({
            "approval_reference": authorization.approval_reference,
            "rights_review_reference": authorization.rights_review_reference,
            "authorization_valid_from_utc": authorization.effective_from_utc,
            "authorization_valid_until_utc": authorization.effective_until_utc,
            "terms_version": authorization.terms_version,
            "reviewer_id": authorization.reviewer_id,
            "reviewed_at_utc": authorization.reviewed_at_utc.isoformat(),
            "authorization_fingerprint": authorization.authorization_fingerprint,
            "approved_competitions_json": json.dumps(sorted(authorization.approved_competitions), separators=(",", ":")),
            "permitted_purposes_json": json.dumps(sorted(authorization.permitted_purposes), separators=(",", ":")),
        })
        return self.append_observation(**observation)

    def append_authorized_observations_batch(
        self,
        *,
        authorization: ProviderAuthorization,
        observations: Sequence[Mapping],
    ) -> tuple[int, ...]:
        """Atomically append a batch after per-record collection and retention checks.

        Each mapping must include a competition field. Authorization provenance
        is attached by this method, not trusted from caller-supplied metadata.
        """
        if not isinstance(authorization, ProviderAuthorization):
            raise PermissionError("explicit provider rights authorization is required")
        if (
            not isinstance(observations, Sequence)
            or isinstance(observations, (str, bytes, bytearray))
            or not observations
        ):
            raise ValueError("authorized observation batch must be a non-empty sequence")
        prepared: list[dict] = []
        for item in observations:
            if not isinstance(item, Mapping):
                raise ValueError("each authorized observation must be a mapping")
            row = dict(item)
            competition = row.pop("competition", None)
            source_name = row.get("source_name")
            observed_at = row.get("observed_at_utc")
            authorization.authorize(
                source_name=source_name, competition=competition,
                purpose="collection", at_utc=observed_at,
            )
            authorization.authorize(
                source_name=source_name, competition=competition,
                purpose="retention", at_utc=observed_at,
            )
            if row.get("approval_reference") not in (None, authorization.approval_reference):
                raise PermissionError("observation approval reference conflicts with authorization")
            if row.get("rights_review_reference") not in (None, authorization.rights_review_reference):
                raise PermissionError("observation rights review reference conflicts with authorization")
            row.update({
                "approval_reference": authorization.approval_reference,
                "rights_review_reference": authorization.rights_review_reference,
                "authorization_valid_from_utc": authorization.effective_from_utc,
                "authorization_valid_until_utc": authorization.effective_until_utc,
                "terms_version": authorization.terms_version,
                "reviewer_id": authorization.reviewer_id,
                "reviewed_at_utc": authorization.reviewed_at_utc.isoformat(),
                "authorization_fingerprint": authorization.authorization_fingerprint,
                "approved_competitions_json": json.dumps(sorted(authorization.approved_competitions), separators=(",", ":")),
                "permitted_purposes_json": json.dumps(sorted(authorization.permitted_purposes), separators=(",", ":")),
            })
            prepared.append(row)
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            return tuple(
                self.append_observation(**row, _connection=connection)
                for row in prepared
            )

    def append_observations_batch(self, observations: Sequence[Mapping]) -> tuple[int, ...]:
        """Append a related observation batch atomically in one SQLite transaction.

        Every item uses the same validation and idempotency rules as
        append_observation. Any invalid row or conflicting retry rolls back
        the entire batch, so callers never observe a partial response batch.
        """
        if (
            not isinstance(observations, Sequence)
            or isinstance(observations, (str, bytes, bytearray))
            or not observations
        ):
            raise ValueError("observation batch must be a non-empty sequence")
        if any(not isinstance(item, Mapping) for item in observations):
            raise ValueError("each observation batch item must be a mapping")
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            return tuple(
                self.append_observation(**dict(item), _connection=connection)
                for item in observations
            )

    def observations_as_of(
        self, cutoff_utc: datetime, *, source_name: str | None = None
    ) -> list[dict]:
        """Return captured events no later than cutoff, in observation order."""
        cutoff = _utc_iso(cutoff_utc, "cutoff_utc")
        query = "SELECT * FROM provider_observations WHERE observed_at_utc <= ?"
        parameters: list[str] = [cutoff]
        if source_name is not None:
            query += " AND source_name = ?"
            parameters.append(source_name)
        query += " ORDER BY observed_at_utc, observation_id"
        with self._connect() as connection:
            rows = connection.execute(query, parameters).fetchall()
        return [dict(row) for row in rows]

    def latest_by_record_as_of(self, cutoff_utc: datetime) -> list[dict]:
        """Return the last captured version of each source record at a cutoff."""
        cutoff = _utc_iso(cutoff_utc, "cutoff_utc")
        query = """
            WITH latest_time AS (
                SELECT source_name, source_record_id,
                       MAX(observed_at_utc) AS latest_observed_at
                FROM provider_observations
                WHERE observed_at_utc <= ?
                GROUP BY source_name, source_record_id
            ),
            latest_event AS (
                SELECT observation.source_name, observation.source_record_id,
                       MAX(observation.observation_id) AS latest_observation_id
                FROM provider_observations AS observation
                JOIN latest_time AS latest
                  ON observation.source_name = latest.source_name
                 AND observation.source_record_id = latest.source_record_id
                 AND observation.observed_at_utc = latest.latest_observed_at
                GROUP BY observation.source_name, observation.source_record_id
            )
            SELECT observation.* FROM provider_observations AS observation
            JOIN latest_event AS latest
              ON observation.observation_id = latest.latest_observation_id
            ORDER BY observation.source_name, observation.source_record_id
        """
        with self._connect() as connection:
            rows = connection.execute(query, (cutoff,)).fetchall()
        return [dict(row) for row in rows]

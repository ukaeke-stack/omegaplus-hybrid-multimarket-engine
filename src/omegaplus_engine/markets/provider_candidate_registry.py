"""Durable provider candidate register with append-only review history.

Discovery records leads only. Explicit, attributable review events control the
current authorization state; candidate capability claims never auto-approve.
"""
from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from .provider_sources import ProviderSourceCandidate, RightsStatus


_STATES = {"approved", "rejected", "suspended", "revoked"}


class ProviderCandidateRegistry:
    def __init__(self, database_path: str | Path) -> None:
        self.path = str(database_path)
        if self.path == ":memory:":
            raise ValueError("durable file-backed SQLite storage is required")
        with closing(self._connect()) as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS provider_candidates (
                    provider_id TEXT PRIMARY KEY,
                    candidate_json TEXT NOT NULL,
                    discovered_at_utc TEXT NOT NULL,
                    updated_at_utc TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS provider_discovery_sightings (
                    sighting_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    provider_id TEXT NOT NULL,
                    adapter_id TEXT NOT NULL,
                    query TEXT NOT NULL,
                    candidate_fingerprint TEXT NOT NULL,
                    observed_at_utc TEXT NOT NULL,
                    FOREIGN KEY(provider_id) REFERENCES provider_candidates(provider_id)
                );
                CREATE INDEX IF NOT EXISTS idx_provider_sightings_identity
                    ON provider_discovery_sightings(provider_id, sighting_id);
                CREATE TRIGGER IF NOT EXISTS provider_discovery_sightings_no_update
                BEFORE UPDATE ON provider_discovery_sightings
                BEGIN SELECT RAISE(ABORT, 'provider discovery history is append-only'); END;
                CREATE TRIGGER IF NOT EXISTS provider_discovery_sightings_no_delete
                BEFORE DELETE ON provider_discovery_sightings
                BEGIN SELECT RAISE(ABORT, 'provider discovery history is append-only'); END;
                CREATE TABLE IF NOT EXISTS provider_discovery_failures (
                    failure_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    adapter_id TEXT NOT NULL,
                    query TEXT NOT NULL,
                    error_code TEXT NOT NULL,
                    disposition TEXT NOT NULL,
                    observed_at_utc TEXT NOT NULL
                );
                CREATE TRIGGER IF NOT EXISTS provider_discovery_failures_no_update
                BEFORE UPDATE ON provider_discovery_failures
                BEGIN SELECT RAISE(ABORT, 'provider discovery failure history is append-only'); END;
                CREATE TRIGGER IF NOT EXISTS provider_discovery_failures_no_delete
                BEFORE DELETE ON provider_discovery_failures
                BEGIN SELECT RAISE(ABORT, 'provider discovery failure history is append-only'); END;
                CREATE TABLE IF NOT EXISTS provider_identity_review_events (
                    event_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    left_provider_id TEXT NOT NULL,
                    right_provider_id TEXT NOT NULL,
                    decision TEXT NOT NULL,
                    reviewer_id TEXT NOT NULL,
                    reason TEXT NOT NULL,
                    evidence_references_json TEXT NOT NULL,
                    reviewed_at_utc TEXT NOT NULL,
                    FOREIGN KEY(left_provider_id) REFERENCES provider_candidates(provider_id),
                    FOREIGN KEY(right_provider_id) REFERENCES provider_candidates(provider_id),
                    CHECK(left_provider_id < right_provider_id),
                    CHECK(decision IN ('same_entity','distinct_entities','inconclusive'))
                );
                CREATE TRIGGER IF NOT EXISTS provider_identity_review_events_no_update
                BEFORE UPDATE ON provider_identity_review_events
                BEGIN SELECT RAISE(ABORT, 'provider identity review history is append-only'); END;
                CREATE TRIGGER IF NOT EXISTS provider_identity_review_events_no_delete
                BEFORE DELETE ON provider_identity_review_events
                BEGIN SELECT RAISE(ABORT, 'provider identity review history is append-only'); END;
                CREATE TABLE IF NOT EXISTS provider_evidence_checks (
                    check_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    provider_id TEXT NOT NULL,
                    evidence_kind TEXT NOT NULL,
                    evidence_url TEXT NOT NULL,
                    outcome TEXT NOT NULL,
                    checked_at_utc TEXT NOT NULL,
                    reviewer_id TEXT NOT NULL,
                    notes TEXT NOT NULL,
                    FOREIGN KEY(provider_id) REFERENCES provider_candidates(provider_id),
                    CHECK(evidence_kind IN ('api_documentation','terms')),
                    CHECK(outcome IN ('verified_unchanged','changed','unavailable','invalid'))
                );
                CREATE INDEX IF NOT EXISTS idx_provider_evidence_latest
                    ON provider_evidence_checks(provider_id,evidence_kind,check_id);
                CREATE TRIGGER IF NOT EXISTS provider_evidence_checks_no_update
                BEFORE UPDATE ON provider_evidence_checks
                BEGIN SELECT RAISE(ABORT, 'provider evidence history is append-only'); END;
                CREATE TRIGGER IF NOT EXISTS provider_evidence_checks_no_delete
                BEFORE DELETE ON provider_evidence_checks
                BEGIN SELECT RAISE(ABORT, 'provider evidence history is append-only'); END;
                CREATE TABLE IF NOT EXISTS provider_evidence_baselines (
                    baseline_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    provider_id TEXT NOT NULL,
                    evidence_kind TEXT NOT NULL,
                    evidence_url TEXT NOT NULL,
                    content_fingerprint TEXT NOT NULL,
                    reviewer_id TEXT NOT NULL,
                    reason TEXT NOT NULL,
                    approved_at_utc TEXT NOT NULL,
                    FOREIGN KEY(provider_id) REFERENCES provider_candidates(provider_id),
                    CHECK(evidence_kind IN ('api_documentation','terms')),
                    CHECK(length(content_fingerprint)=64)
                );
                CREATE INDEX IF NOT EXISTS idx_provider_evidence_baselines_latest
                    ON provider_evidence_baselines(provider_id,evidence_kind,baseline_id);
                CREATE TRIGGER IF NOT EXISTS provider_evidence_baselines_no_update
                BEFORE UPDATE ON provider_evidence_baselines
                BEGIN SELECT RAISE(ABORT, 'provider evidence baseline history is append-only'); END;
                CREATE TRIGGER IF NOT EXISTS provider_evidence_baselines_no_delete
                BEFORE DELETE ON provider_evidence_baselines
                BEGIN SELECT RAISE(ABORT, 'provider evidence baseline history is append-only'); END;
                CREATE TABLE IF NOT EXISTS provider_evidence_verification_events (
                    verification_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    provider_id TEXT NOT NULL,
                    evidence_kind TEXT NOT NULL,
                    evidence_url TEXT NOT NULL,
                    baseline_id INTEGER,
                    outcome TEXT NOT NULL,
                    content_fingerprint TEXT,
                    failure_code TEXT,
                    http_status INTEGER,
                    checked_at_utc TEXT NOT NULL,
                    FOREIGN KEY(provider_id) REFERENCES provider_candidates(provider_id),
                    FOREIGN KEY(baseline_id) REFERENCES provider_evidence_baselines(baseline_id),
                    CHECK(evidence_kind IN ('api_documentation','terms')),
                    CHECK(outcome IN ('baseline_required','verified_unchanged','changed','unavailable','invalid'))
                );
                CREATE INDEX IF NOT EXISTS idx_provider_evidence_verification_latest
                    ON provider_evidence_verification_events(provider_id,evidence_kind,verification_id);
                CREATE TRIGGER IF NOT EXISTS provider_evidence_verification_no_update
                BEFORE UPDATE ON provider_evidence_verification_events
                BEGIN SELECT RAISE(ABORT, 'provider evidence verification history is append-only'); END;
                CREATE TRIGGER IF NOT EXISTS provider_evidence_verification_no_delete
                BEFORE DELETE ON provider_evidence_verification_events
                BEGIN SELECT RAISE(ABORT, 'provider evidence verification history is append-only'); END;
                CREATE TABLE IF NOT EXISTS provider_evidence_retry_events (
                    retry_event_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    provider_id TEXT NOT NULL,
                    evidence_kind TEXT NOT NULL,
                    evidence_url TEXT NOT NULL,
                    state TEXT NOT NULL,
                    retry_eligible_at_utc TEXT,
                    reason_code TEXT NOT NULL,
                    recorded_at_utc TEXT NOT NULL,
                    FOREIGN KEY(provider_id) REFERENCES provider_candidates(provider_id),
                    CHECK(evidence_kind IN ('api_documentation','terms')),
                    CHECK(state IN ('scheduled','completed','blocked'))
                );
                CREATE INDEX IF NOT EXISTS idx_provider_evidence_retry_latest
                    ON provider_evidence_retry_events(provider_id,evidence_kind,retry_event_id);
                CREATE TRIGGER IF NOT EXISTS provider_evidence_retry_events_no_update
                BEFORE UPDATE ON provider_evidence_retry_events
                BEGIN SELECT RAISE(ABORT, 'provider evidence retry history is append-only'); END;
                CREATE TRIGGER IF NOT EXISTS provider_evidence_retry_events_no_delete
                BEFORE DELETE ON provider_evidence_retry_events
                BEGIN SELECT RAISE(ABORT, 'provider evidence retry history is append-only'); END;
                CREATE TABLE IF NOT EXISTS provider_evidence_retry_lease_events (
                    lease_event_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    retry_event_id INTEGER NOT NULL,
                    provider_id TEXT NOT NULL,
                    evidence_kind TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    lease_token TEXT,
                    lease_owner TEXT NOT NULL,
                    lease_expires_at_utc TEXT,
                    reason_code TEXT NOT NULL,
                    recorded_at_utc TEXT NOT NULL,
                    FOREIGN KEY(retry_event_id) REFERENCES provider_evidence_retry_events(retry_event_id),
                    CHECK(evidence_kind IN ('api_documentation','terms')),
                    CHECK(event_type IN ('claimed','reclaimed','completed','released','blocked','worker_error'))
                );
                CREATE INDEX IF NOT EXISTS idx_evidence_retry_lease_latest
                    ON provider_evidence_retry_lease_events(retry_event_id,lease_event_id);
                CREATE TRIGGER IF NOT EXISTS provider_evidence_retry_lease_events_no_update
                BEFORE UPDATE ON provider_evidence_retry_lease_events
                BEGIN SELECT RAISE(ABORT, 'provider retry lease history is append-only'); END;
                CREATE TRIGGER IF NOT EXISTS provider_evidence_retry_lease_events_no_delete
                BEFORE DELETE ON provider_evidence_retry_lease_events
                BEGIN SELECT RAISE(ABORT, 'provider retry lease history is append-only'); END;
                CREATE TABLE IF NOT EXISTS provider_review_events (
                    event_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    provider_id TEXT NOT NULL,
                    decision TEXT NOT NULL,
                    reviewer_id TEXT NOT NULL,
                    reason TEXT NOT NULL,
                    evidence_references_json TEXT NOT NULL,
                    reviewed_at_utc TEXT NOT NULL,
                    valid_from_utc TEXT,
                    valid_until_utc TEXT,
                    FOREIGN KEY(provider_id) REFERENCES provider_candidates(provider_id)
                );
                CREATE INDEX IF NOT EXISTS idx_provider_review_history
                    ON provider_review_events(provider_id, event_id);
                CREATE TRIGGER IF NOT EXISTS provider_review_events_no_update
                BEFORE UPDATE ON provider_review_events
                BEGIN SELECT RAISE(ABORT, 'provider review history is append-only'); END;
                CREATE TRIGGER IF NOT EXISTS provider_review_events_no_delete
                BEFORE DELETE ON provider_review_events
                BEGIN SELECT RAISE(ABORT, 'provider review history is append-only'); END;
            """)
            columns = {row["name"] for row in db.execute("PRAGMA table_info(provider_review_events)")}
            if "valid_from_utc" not in columns:
                db.execute("ALTER TABLE provider_review_events ADD COLUMN valid_from_utc TEXT")
            if "valid_until_utc" not in columns:
                db.execute("ALTER TABLE provider_review_events ADD COLUMN valid_until_utc TEXT")

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path, timeout=10, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("PRAGMA synchronous=FULL")
        return db

    @staticmethod
    def _utc(value: datetime) -> str:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("timestamp must be timezone-aware")
        return value.astimezone(timezone.utc).isoformat()

    @staticmethod
    def _candidate_payload(candidate: ProviderSourceCandidate) -> str:
        data = {
            field: getattr(candidate, field)
            for field in candidate.__dataclass_fields__
        }
        data["rights_status"] = candidate.rights_status.value
        if candidate.reviewed_at is not None:
            data["reviewed_at"] = candidate.reviewed_at.isoformat()
        return json.dumps(data, sort_keys=True, separators=(",", ":"))

    def record_discovery(self, candidate: ProviderSourceCandidate, *, discovered_at_utc: datetime) -> bool:
        if not isinstance(candidate, ProviderSourceCandidate):
            raise TypeError("candidate must be ProviderSourceCandidate")
        if candidate.rights_status is not RightsStatus.UNREVIEWED:
            raise ValueError("discovery intake accepts only unreviewed candidates")
        timestamp = self._utc(discovered_at_utc)
        payload = self._candidate_payload(candidate)
        with closing(self._connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT candidate_json FROM provider_candidates WHERE provider_id=?",
                (candidate.provider_id,),
            ).fetchone()
            if row is not None:
                existing = json.loads(row["candidate_json"])
                incoming = json.loads(payload)
                if existing != incoming:
                    raise ValueError("provider candidate identity already exists with different evidence")
                db.commit()
                return False
            db.execute(
                "INSERT INTO provider_candidates VALUES(?,?,?,?)",
                (candidate.provider_id, payload, timestamp, timestamp),
            )
            db.commit()
        return True

    def record_discoveries(
        self, candidates: tuple[ProviderSourceCandidate, ...], *, discovered_at_utc: datetime,
        observations: tuple = (), candidate_fingerprints: dict[str, str] | None = None,
        failures: tuple = (),
    ) -> tuple[bool, ...]:
        """Atomically insert a batch of unreviewed leads or leave the registry unchanged.

        The returned booleans correspond to input order: True means inserted;
        False means an identical immutable candidate already existed.
        """
        if not isinstance(candidates, tuple):
            raise TypeError("candidates must be a tuple")
        timestamp = self._utc(discovered_at_utc)
        prepared: list[tuple[ProviderSourceCandidate, str]] = []
        seen: dict[str, str] = {}
        for candidate in candidates:
            if not isinstance(candidate, ProviderSourceCandidate):
                raise TypeError("every candidate must be ProviderSourceCandidate")
            if candidate.rights_status is not RightsStatus.UNREVIEWED:
                raise ValueError("discovery intake accepts only unreviewed candidates")
            payload = self._candidate_payload(candidate)
            prior = seen.get(candidate.provider_id)
            if prior is not None:
                if prior != payload:
                    raise ValueError("batch contains conflicting evidence for one provider identity")
                raise ValueError("batch contains duplicate provider identity")
            seen[candidate.provider_id] = payload
            prepared.append((candidate, payload))

        fingerprints = candidate_fingerprints or {}
        for item in observations:
            values = (
                getattr(item, "provider_id", None),
                getattr(item, "adapter_id", None),
                getattr(item, "query", None),
            )
            if not all(isinstance(value, str) and value.strip() for value in values):
                raise ValueError("sighting requires provider, adapter, and query")
            if not isinstance(fingerprints.get(values[0]), str) or not fingerprints[values[0]]:
                raise ValueError("sighting requires a candidate fingerprint")

        for failure in failures:
            values = (
                getattr(failure, "adapter_id", None),
                getattr(failure, "query", None),
                getattr(failure, "error_code", None),
                getattr(getattr(failure, "disposition", None), "value", None),
            )
            if not all(isinstance(value, str) and value.strip() for value in values):
                raise ValueError("failure audit requires sanitized adapter, query, code, and disposition")
            if len(values[2]) > 80:
                raise ValueError("failure error code exceeds audit limit")

        outcomes: list[bool] = []
        with closing(self._connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            for candidate, payload in prepared:
                row = db.execute(
                    "SELECT candidate_json FROM provider_candidates WHERE provider_id=?",
                    (candidate.provider_id,),
                ).fetchone()
                if row is not None and json.loads(row["candidate_json"]) != json.loads(payload):
                    raise ValueError("provider candidate identity already exists with different evidence")
                outcomes.append(row is None)
            for (candidate, payload), inserted in zip(prepared, outcomes):
                if inserted:
                    db.execute(
                        "INSERT INTO provider_candidates VALUES(?,?,?,?)",
                        (candidate.provider_id, payload, timestamp, timestamp),
                    )
            for item in observations:
                db.execute(
                    """INSERT INTO provider_discovery_sightings
                       (provider_id,adapter_id,query,candidate_fingerprint,observed_at_utc)
                       VALUES(?,?,?,?,?)""",
                    (item.provider_id, item.adapter_id, item.query,
                     fingerprints[item.provider_id], timestamp),
                )
            for failure in failures:
                db.execute(
                    """INSERT INTO provider_discovery_failures
                       (adapter_id,query,error_code,disposition,observed_at_utc)
                       VALUES(?,?,?,?,?)""",
                    (failure.adapter_id, failure.query, failure.error_code,
                     failure.disposition.value, timestamp),
                )
            db.commit()
        return tuple(outcomes)

    def discovery_failure_history(self) -> tuple[dict, ...]:
        with closing(self._connect()) as db:
            rows = db.execute(
                """SELECT failure_id,adapter_id,query,error_code,disposition,observed_at_utc
                   FROM provider_discovery_failures ORDER BY failure_id"""
            ).fetchall()
        return tuple(dict(row) for row in rows)

    def record_sightings(
        self, observations: tuple, *, candidate_fingerprints: dict[str, str],
        observed_at_utc: datetime,
    ) -> int:
        """Append source-level sightings for already-registered candidates."""
        timestamp = self._utc(observed_at_utc)
        if not isinstance(observations, tuple):
            raise TypeError("observations must be a tuple")
        with closing(self._connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            for item in observations:
                provider_id = getattr(item, "provider_id", None)
                adapter_id = getattr(item, "adapter_id", None)
                query = getattr(item, "query", None)
                if not all(isinstance(value, str) and value.strip()
                           for value in (provider_id, adapter_id, query)):
                    raise ValueError("sighting requires provider, adapter, and query")
                row = db.execute(
                    "SELECT 1 FROM provider_candidates WHERE provider_id=?",
                    (provider_id,),
                ).fetchone()
                if row is None:
                    raise KeyError("sighting provider has not been registered")
                fingerprint = candidate_fingerprints.get(provider_id)
                if not isinstance(fingerprint, str) or not fingerprint:
                    raise ValueError("sighting requires a candidate fingerprint")
                db.execute(
                    """INSERT INTO provider_discovery_sightings
                       (provider_id,adapter_id,query,candidate_fingerprint,observed_at_utc)
                       VALUES(?,?,?,?,?)""",
                    (provider_id, adapter_id, query, fingerprint, timestamp),
                )
            db.commit()
        return len(observations)

    def discovery_history(self, provider_id: str) -> tuple[dict, ...]:
        with closing(self._connect()) as db:
            rows = db.execute(
                """SELECT sighting_id,provider_id,adapter_id,query,
                          candidate_fingerprint,observed_at_utc
                   FROM provider_discovery_sightings WHERE provider_id=?
                   ORDER BY sighting_id""", (provider_id,)
            ).fetchall()
        return tuple(dict(row) for row in rows)

    def review(
        self, provider_id: str, *, decision: str, reviewer_id: str, reason: str,
        evidence_references: tuple[str, ...], reviewed_at_utc: datetime,
        valid_from_utc: datetime | None = None, valid_until_utc: datetime | None = None,
    ) -> int:
        if decision not in _STATES:
            raise ValueError("decision must be approved, rejected, suspended, or revoked")
        if not provider_id.strip() or not reviewer_id.strip() or not reason.strip():
            raise ValueError("provider, reviewer identity, and review reason are required")
        if not evidence_references or any(not ref.strip() for ref in evidence_references):
            raise ValueError("at least one non-empty evidence reference is required")
        timestamp = self._utc(reviewed_at_utc)
        valid_from = self._utc(valid_from_utc) if valid_from_utc is not None else None
        valid_until = self._utc(valid_until_utc) if valid_until_utc is not None else None
        if decision == "approved":
            if valid_from is None or valid_until is None:
                raise ValueError("approval requires explicit validity bounds")
            if valid_from < timestamp:
                raise ValueError("approval cannot become valid before its review timestamp")
            if valid_until <= valid_from:
                raise ValueError("approval validity end must follow its start")
        elif valid_from is not None or valid_until is not None:
            raise ValueError("validity bounds apply only to approval decisions")
        with closing(self._connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT 1 FROM provider_candidates WHERE provider_id=?", (provider_id,)).fetchone() is None:
                raise KeyError("provider candidate has not been discovered")
            cursor = db.execute(
                """INSERT INTO provider_review_events
                   (provider_id,decision,reviewer_id,reason,evidence_references_json,reviewed_at_utc,
                    valid_from_utc,valid_until_utc)
                   VALUES(?,?,?,?,?,?,?,?)""",
                (provider_id, decision, reviewer_id, reason,
                 json.dumps(evidence_references, separators=(",", ":")), timestamp,
                 valid_from, valid_until),
            )
            db.commit()
            return int(cursor.lastrowid)

    def approve_evidence_baseline(
        self, provider_id: str, *, evidence_kind: str, evidence_url: str,
        content_fingerprint: str, reviewer_id: str, reason: str,
        approved_at_utc: datetime,
    ) -> int:
        """Append a human-approved content baseline; automation cannot approve it."""
        import re
        if evidence_kind not in {"api_documentation", "terms"}:
            raise ValueError("evidence kind must be api_documentation or terms")
        if not re.fullmatch(r"[0-9a-f]{64}", content_fingerprint or ""):
            raise ValueError("baseline fingerprint must be a lowercase SHA-256 hex digest")
        if (not reviewer_id.strip() or reviewer_id.strip().lower().startswith("automated")
                or not reason.strip()):
            raise ValueError("human reviewer identity and baseline rationale are required")
        timestamp = self._utc(approved_at_utc)
        with closing(self._connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT candidate_json FROM provider_candidates WHERE provider_id=?", (provider_id,)).fetchone()
            if row is None:
                raise KeyError("provider candidate has not been discovered")
            candidate = json.loads(row["candidate_json"])
            expected = candidate["official_api_documentation"] if evidence_kind == "api_documentation" else candidate["terms_reference"]
            if evidence_url != expected:
                raise ValueError("baseline URL must match the registered candidate reference")
            cursor = db.execute(
                """INSERT INTO provider_evidence_baselines
                   (provider_id,evidence_kind,evidence_url,content_fingerprint,reviewer_id,reason,approved_at_utc)
                   VALUES(?,?,?,?,?,?,?)""",
                (provider_id,evidence_kind,evidence_url,content_fingerprint,reviewer_id,reason,timestamp),
            )
            db.commit()
            return int(cursor.lastrowid)

    def record_automated_evidence_verification(
        self, provider_id: str, *, evidence_kind: str, probe,
        checked_at_utc: datetime, retry_eligible_at_utc: datetime | None = None,
    ) -> dict:
        """Classify and atomically persist a check against a human-approved baseline."""
        from dataclasses import replace
        from .provider_evidence_verification import classify_evidence_probe
        if evidence_kind not in {"api_documentation", "terms"}:
            raise ValueError("evidence kind must be api_documentation or terms")
        timestamp = self._utc(checked_at_utc)
        with closing(self._connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT candidate_json FROM provider_candidates WHERE provider_id=?", (provider_id,)).fetchone()
            if row is None:
                raise KeyError("provider candidate has not been discovered")
            candidate = json.loads(row["candidate_json"])
            expected_url = candidate["official_api_documentation"] if evidence_kind == "api_documentation" else candidate["terms_reference"]
            if getattr(probe, "registered_url", None) != expected_url:
                raise ValueError("probe URL must match the registered candidate reference")
            baseline = db.execute(
                """SELECT * FROM provider_evidence_baselines
                   WHERE provider_id=? AND evidence_kind=? ORDER BY baseline_id DESC LIMIT 1""",
                (provider_id,evidence_kind),
            ).fetchone()
            baseline_fingerprint = baseline["content_fingerprint"] if baseline else None
            trusted_probe = replace(probe, baseline_fingerprint=baseline_fingerprint)
            verification = classify_evidence_probe(trusted_probe)
            baseline_id = baseline["baseline_id"] if baseline else None
            cursor = db.execute(
                """INSERT INTO provider_evidence_verification_events
                   (provider_id,evidence_kind,evidence_url,baseline_id,outcome,content_fingerprint,
                    failure_code,http_status,checked_at_utc)
                   VALUES(?,?,?,?,?,?,?,?,?)""",
                (provider_id,evidence_kind,expected_url,baseline_id,verification.outcome.value,
                 verification.content_fingerprint,verification.failure_code,verification.http_status,timestamp),
            )
            verification_id = int(cursor.lastrowid)
            check_id = None
            if verification.outcome.value in {"verified_unchanged","changed","unavailable","invalid"}:
                check = db.execute(
                    """INSERT INTO provider_evidence_checks
                       (provider_id,evidence_kind,evidence_url,outcome,checked_at_utc,reviewer_id,notes)
                       VALUES(?,?,?,?,?,?,?)""",
                    (provider_id,evidence_kind,expected_url,verification.outcome.value,
                     timestamp,"automated-verifier",verification.failure_code or "Matched human-approved content fingerprint."),
                )
                check_id = int(check.lastrowid)
            retry_state = None
            if verification.outcome.value == "unavailable":
                if retry_eligible_at_utc is None:
                    retry_state = "blocked"
                    retry_at = None
                    reason = verification.failure_code or "retry_not_scheduled"
                else:
                    retry_state = "scheduled"
                    retry_at = self._utc(retry_eligible_at_utc)
                    if datetime.fromisoformat(retry_at) <= datetime.fromisoformat(timestamp):
                        raise ValueError("retry eligibility must be later than verification time")
                    reason = verification.failure_code or "transient_unavailable"
            elif verification.outcome.value in {"changed", "invalid"}:
                retry_state, retry_at = "blocked", None
                reason = verification.failure_code or verification.outcome.value
            elif verification.outcome.value == "verified_unchanged":
                retry_state, retry_at, reason = "completed", None, "evidence_verified"
            else:
                retry_state, retry_at, reason = "blocked", None, "human_baseline_required"
            db.execute(
                """INSERT INTO provider_evidence_retry_events
                   (provider_id,evidence_kind,evidence_url,state,retry_eligible_at_utc,reason_code,recorded_at_utc)
                   VALUES(?,?,?,?,?,?,?)""",
                (provider_id,evidence_kind,expected_url,retry_state,retry_at,reason,timestamp),
            )
            db.commit()
        return {
            "verification_id": verification_id, "check_id": check_id,
            "retry_state": retry_state, "retry_eligible_at_utc": retry_at,
            "provider_id": provider_id, "evidence_kind": evidence_kind,
            "outcome": verification.outcome.value,
            "content_fingerprint": verification.content_fingerprint,
            "failure_code": verification.failure_code, "http_status": verification.http_status,
            "baseline_id": baseline_id,
        }

    def evidence_retry_history(self, provider_id: str) -> tuple[dict, ...]:
        with closing(self._connect()) as db:
            rows = db.execute(
                """SELECT * FROM provider_evidence_retry_events
                   WHERE provider_id=? ORDER BY retry_event_id""", (provider_id,)
            ).fetchall()
        return tuple(dict(row) for row in rows)

    def recover_blocked_evidence_retry(
        self, provider_id: str, *, evidence_kind: str, reviewer_id: str,
        reason: str, evidence_references: tuple[str, ...],
        now_utc: datetime, retry_eligible_at_utc: datetime,
        max_attempts: int = 5,
    ) -> int:
        """Append a human-authorized retry for a blocked item without resetting attempts."""
        if evidence_kind not in {"api_documentation", "terms"}:
            raise ValueError("evidence kind must be api_documentation or terms")
        if not isinstance(reviewer_id, str) or not reviewer_id.strip():
            raise ValueError("reviewer identity is required")
        if reviewer_id.strip().lower().startswith("automated"):
            raise ValueError("dead-letter recovery requires a human reviewer")
        if not isinstance(reason, str) or not reason.strip():
            raise ValueError("recovery reason is required")
        if not isinstance(evidence_references, tuple) or not evidence_references or any(
            not isinstance(ref, str) or not ref.strip() for ref in evidence_references
        ):
            raise ValueError("one or more evidence references are required")
        if isinstance(max_attempts, bool) or not isinstance(max_attempts, int) or max_attempts < 1:
            raise ValueError("max_attempts must be a positive integer")
        now_text = self._utc(now_utc)
        retry_at = self._utc(retry_eligible_at_utc)
        now = datetime.fromisoformat(now_text)
        if datetime.fromisoformat(retry_at) <= now:
            raise ValueError("recovered retry must be scheduled for a future time")
        with closing(self._connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("""
                CREATE TABLE IF NOT EXISTS provider_evidence_retry_recovery_events (
                    recovery_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    provider_id TEXT NOT NULL,
                    evidence_kind TEXT NOT NULL,
                    prior_retry_event_id INTEGER NOT NULL,
                    new_retry_event_id INTEGER NOT NULL,
                    reviewer_id TEXT NOT NULL,
                    reason TEXT NOT NULL,
                    evidence_references_json TEXT NOT NULL,
                    recovered_at_utc TEXT NOT NULL,
                    FOREIGN KEY(provider_id) REFERENCES provider_candidates(provider_id),
                    FOREIGN KEY(prior_retry_event_id) REFERENCES provider_evidence_retry_events(retry_event_id),
                    FOREIGN KEY(new_retry_event_id) REFERENCES provider_evidence_retry_events(retry_event_id),
                    CHECK(evidence_kind IN ('api_documentation','terms'))
                )
            """)
            db.execute("""
                CREATE TRIGGER IF NOT EXISTS provider_evidence_retry_recovery_no_update
                BEFORE UPDATE ON provider_evidence_retry_recovery_events
                BEGIN SELECT RAISE(ABORT, 'provider retry recovery history is append-only'); END
            """)
            db.execute("""
                CREATE TRIGGER IF NOT EXISTS provider_evidence_retry_recovery_no_delete
                BEFORE DELETE ON provider_evidence_retry_recovery_events
                BEGIN SELECT RAISE(ABORT, 'provider retry recovery history is append-only'); END
            """)
            candidate_row = db.execute(
                "SELECT candidate_json FROM provider_candidates WHERE provider_id=?",
                (provider_id,),
            ).fetchone()
            if candidate_row is None:
                raise KeyError("provider candidate has not been discovered")
            candidate = json.loads(candidate_row["candidate_json"])
            expected_url = (
                candidate["official_api_documentation"]
                if evidence_kind == "api_documentation" else candidate["terms_reference"]
            )
            latest = db.execute(
                """SELECT * FROM provider_evidence_retry_events
                   WHERE provider_id=? AND evidence_kind=?
                   ORDER BY retry_event_id DESC LIMIT 1""",
                (provider_id, evidence_kind),
            ).fetchone()
            if latest is None or latest["state"] != "blocked":
                raise ValueError("only the latest blocked retry can be recovered")
            if latest["evidence_url"] != expected_url:
                raise ValueError("blocked retry URL no longer matches registered evidence")
            latest_lease = db.execute(
                """SELECT event_type,lease_expires_at_utc FROM provider_evidence_retry_lease_events
                   WHERE provider_id=? AND evidence_kind=? ORDER BY lease_event_id DESC LIMIT 1""",
                (provider_id, evidence_kind),
            ).fetchone()
            if (latest_lease is not None
                and latest_lease["event_type"] in {"claimed", "reclaimed"}
                and latest_lease["lease_expires_at_utc"]
                and latest_lease["lease_expires_at_utc"] > now_text):
                raise ValueError("an active retry lease must finish or expire before recovery")
            review = db.execute(
                """SELECT decision,reviewer_id,reviewed_at_utc,valid_from_utc,valid_until_utc
                   FROM provider_review_events WHERE provider_id=?
                   ORDER BY event_id DESC LIMIT 1""",
                (provider_id,),
            ).fetchone()
            if (review is None or review["decision"] != "approved"
                or not review["valid_from_utc"] or not review["valid_until_utc"]
                or not (review["valid_from_utc"] <= now_text < review["valid_until_utc"])):
                raise ValueError("current bounded provider rights approval is required")
            approval_data = {
                **candidate, "rights_status": RightsStatus.APPROVED,
                "approved_by": review["reviewer_id"],
                "reviewed_at": datetime.fromisoformat(review["reviewed_at_utc"]),
            }
            if not ProviderSourceCandidate(**approval_data).assessment().eligible_for_live_capture:
                raise ValueError("provider capability or rights gate failed")
            for kind in ("api_documentation", "terms"):
                check = db.execute(
                    """SELECT outcome,evidence_url,checked_at_utc FROM provider_evidence_checks
                       WHERE provider_id=? AND evidence_kind=? ORDER BY check_id DESC LIMIT 1""",
                    (provider_id, kind),
                ).fetchone()
                expected = candidate["official_api_documentation"] if kind == "api_documentation" else candidate["terms_reference"]
                if (check is None or check["outcome"] != "verified_unchanged"
                    or check["evidence_url"] != expected):
                    raise ValueError("both provider evidence checks must be verified and current")
                age = (now - datetime.fromisoformat(check["checked_at_utc"])).total_seconds()
                if age < 0 or age > 30 * 86400:
                    raise ValueError("provider evidence checks are stale or future-dated")
            attempts = db.execute(
                """SELECT COUNT(*) FROM provider_evidence_retry_lease_events
                   WHERE provider_id=? AND evidence_kind=?
                     AND event_type IN ('claimed','reclaimed')""",
                (provider_id, evidence_kind),
            ).fetchone()[0]
            if attempts >= max_attempts:
                raise ValueError("retry attempt ceiling reached; human recovery cannot reset it")
            cursor = db.execute(
                """INSERT INTO provider_evidence_retry_events
                   (provider_id,evidence_kind,evidence_url,state,retry_eligible_at_utc,reason_code,recorded_at_utc)
                   VALUES(?,?,?,'scheduled',?,'human_dead_letter_recovery',?)""",
                (provider_id,evidence_kind,expected_url,retry_at,now_text),
            )
            new_retry_id = int(cursor.lastrowid)
            db.execute(
                """INSERT INTO provider_evidence_retry_recovery_events
                   (provider_id,evidence_kind,prior_retry_event_id,new_retry_event_id,
                    reviewer_id,reason,evidence_references_json,recovered_at_utc)
                   VALUES(?,?,?,?,?,?,?,?)""",
                (provider_id,evidence_kind,latest["retry_event_id"],new_retry_id,
                 reviewer_id.strip(),reason.strip(),
                 json.dumps(evidence_references,separators=(",",":")),now_text),
            )
            db.commit()
            return new_retry_id

    def evidence_retry_recovery_history(self, provider_id: str) -> tuple[dict, ...]:
        with closing(self._connect()) as db:
            rows = db.execute(
                """SELECT * FROM provider_evidence_retry_recovery_events
                   WHERE provider_id=? ORDER BY recovery_id""",
                (provider_id,),
            ).fetchall()
        return tuple({
            **{key: row[key] for key in (
                "recovery_id","provider_id","evidence_kind","prior_retry_event_id",
                "new_retry_event_id","reviewer_id","reason","recovered_at_utc"
            )},
            "evidence_references": tuple(json.loads(row["evidence_references_json"])),
        } for row in rows)

    def due_evidence_retries(self, *, now_utc: datetime) -> tuple[dict, ...]:
        """Return only latest scheduled retry events whose eligibility time has arrived."""
        now = self._utc(now_utc)
        with closing(self._connect()) as db:
            rows = db.execute(
                """SELECT e.* FROM provider_evidence_retry_events e
                   WHERE e.state='scheduled'
                     AND e.retry_event_id=(
                       SELECT MAX(latest.retry_event_id) FROM provider_evidence_retry_events latest
                       WHERE latest.provider_id=e.provider_id AND latest.evidence_kind=e.evidence_kind
                     )
                     AND e.retry_eligible_at_utc<=?
                   ORDER BY e.retry_eligible_at_utc,e.provider_id,e.evidence_kind""",
                (now,),
            ).fetchall()
        return tuple(dict(row) for row in rows)

    def evidence_retry_queue_health(
        self, *, now_utc: datetime, max_attempts: int = 5,
        evidence_max_age_days: int = 30,
    ) -> dict:
        """Return a read-only, deterministic operational snapshot of evidence retries."""
        if isinstance(max_attempts, bool) or not isinstance(max_attempts, int) or max_attempts < 1:
            raise ValueError("max_attempts must be a positive integer")
        now_text = self._utc(now_utc)
        now = datetime.fromisoformat(now_text)
        with closing(self._connect()) as db:
            provider_rows = db.execute(
                "SELECT provider_id FROM provider_candidates ORDER BY provider_id"
            ).fetchall()
            retry_rows = db.execute(
                """SELECT e.* FROM provider_evidence_retry_events e
                   WHERE e.retry_event_id=(SELECT MAX(x.retry_event_id)
                     FROM provider_evidence_retry_events x
                     WHERE x.provider_id=e.provider_id AND x.evidence_kind=e.evidence_kind)
                   ORDER BY e.provider_id,e.evidence_kind"""
            ).fetchall()
            lease_rows = db.execute(
                """SELECT l.* FROM provider_evidence_retry_lease_events l
                   WHERE l.lease_event_id=(SELECT MAX(x.lease_event_id)
                     FROM provider_evidence_retry_lease_events x
                     WHERE x.provider_id=l.provider_id AND x.evidence_kind=l.evidence_kind)
                   ORDER BY l.provider_id,l.evidence_kind"""
            ).fetchall()
            attempt_rows = db.execute(
                """SELECT provider_id,evidence_kind,COUNT(*) AS attempts
                   FROM provider_evidence_retry_lease_events
                   WHERE event_type IN ('claimed','reclaimed')
                   GROUP BY provider_id,evidence_kind"""
            ).fetchall()
            failure_rows = db.execute(
                """SELECT provider_id,evidence_kind,COUNT(*) AS failures
                   FROM provider_evidence_retry_lease_events
                   WHERE event_type='worker_error'
                   GROUP BY provider_id,evidence_kind"""
            ).fetchall()

        retries = {(r["provider_id"], r["evidence_kind"]): dict(r) for r in retry_rows}
        leases = {(r["provider_id"], r["evidence_kind"]): dict(r) for r in lease_rows}
        attempts = {(r["provider_id"], r["evidence_kind"]): int(r["attempts"]) for r in attempt_rows}
        failures = {(r["provider_id"], r["evidence_kind"]): int(r["failures"]) for r in failure_rows}
        items = []
        counts = {
            "scheduled_due": 0, "scheduled_future": 0, "active_leases": 0,
            "expired_leases": 0, "blocked": 0, "completed": 0,
            "worker_errors": 0, "latest_worker_error_leases": 0, "attempts_exhausted": 0,
            "stale_or_missing_evidence": 0, "repeated_failures": 0,
        }
        for provider_row in provider_rows:
            provider_id = provider_row["provider_id"]
            freshness = self.evidence_freshness(
                provider_id, now_utc=now_utc, max_age_days=evidence_max_age_days
            )
            for kind in ("api_documentation", "terms"):
                key = (provider_id, kind)
                retry = retries.get(key)
                lease = leases.get(key)
                attempt_count = attempts.get(key, 0)
                retry_state = retry["state"] if retry else "none"
                lease_state = lease["event_type"] if lease else "none"
                lease_expiry = lease.get("lease_expires_at_utc") if lease else None
                if retry_state == "scheduled":
                    if retry.get("retry_eligible_at_utc") and retry["retry_eligible_at_utc"] <= now_text:
                        counts["scheduled_due"] += 1
                    else:
                        counts["scheduled_future"] += 1
                elif retry_state == "blocked":
                    counts["blocked"] += 1
                elif retry_state == "completed":
                    counts["completed"] += 1
                if lease_state in {"claimed", "reclaimed"}:
                    if lease_expiry and lease_expiry > now_text:
                        lease_state = "active"
                        counts["active_leases"] += 1
                    else:
                        lease_state = "expired"
                        counts["expired_leases"] += 1
                if lease_state == "worker_error":
                    counts["latest_worker_error_leases"] += 1
                counts["worker_errors"] += failures.get(key, 0)
                exhausted = attempt_count >= max_attempts and retry_state == "scheduled"
                if exhausted:
                    counts["attempts_exhausted"] += 1
                evidence_status = freshness[kind]["status"]
                if evidence_status != "fresh":
                    counts["stale_or_missing_evidence"] += 1
                worker_error_count = failures.get(key, 0)
                repeated = worker_error_count >= 2
                if repeated:
                    counts["repeated_failures"] += 1
                items.append({
                    "provider_id": provider_id, "evidence_kind": kind,
                    "retry_state": retry_state,
                    "retry_eligible_at_utc": retry.get("retry_eligible_at_utc") if retry else None,
                    "retry_reason_code": retry.get("reason_code") if retry else None,
                    "lease_state": lease_state, "lease_expires_at_utc": lease_expiry,
                    "lease_reason_code": lease.get("reason_code") if lease else None,
                    "attempt_count": attempt_count, "attempts_exhausted": exhausted,
                    "worker_error_count": worker_error_count,
                    "evidence_status": evidence_status,
                    "evidence_checked_at_utc": freshness[kind].get("checked_at_utc"),
                    "repeated_worker_failure": repeated,
                })
        return {
            "generated_at_utc": now_text, "max_attempts": max_attempts,
            "evidence_max_age_days": evidence_max_age_days,
            "counts": counts, "items": tuple(items),
        }

    def claim_due_evidence_retry(
        self, *, now_utc: datetime, lease_owner: str,
        lease_seconds: int = 120, max_attempts: int = 5,
    ) -> dict | None:
        """Atomically claim one due retry; current approval is rechecked under the write lock."""
        from uuid import uuid4
        if not isinstance(lease_owner, str) or not lease_owner.strip() or len(lease_owner) > 120:
            raise ValueError("lease_owner must be a non-empty identifier of at most 120 characters")
        if isinstance(lease_seconds, bool) or not isinstance(lease_seconds, int) or lease_seconds < 1:
            raise ValueError("lease_seconds must be a positive integer")
        if isinstance(max_attempts, bool) or not isinstance(max_attempts, int) or max_attempts < 1:
            raise ValueError("max_attempts must be a positive integer")
        now_text = self._utc(now_utc)
        now = datetime.fromisoformat(now_text)
        expires = self._utc(now + __import__("datetime").timedelta(seconds=lease_seconds))
        with closing(self._connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            rows = db.execute(
                """SELECT e.* FROM provider_evidence_retry_events e
                   WHERE e.state='scheduled'
                     AND e.retry_event_id=(SELECT MAX(x.retry_event_id)
                       FROM provider_evidence_retry_events x
                       WHERE x.provider_id=e.provider_id AND x.evidence_kind=e.evidence_kind)
                     AND e.retry_eligible_at_utc<=?
                   ORDER BY e.retry_eligible_at_utc,e.retry_event_id""", (now_text,)
            ).fetchall()
            for row in rows:
                latest = db.execute(
                    """SELECT * FROM provider_evidence_retry_lease_events
                       WHERE retry_event_id=? ORDER BY lease_event_id DESC LIMIT 1""",
                    (row["retry_event_id"],),
                ).fetchone()
                if latest is not None and latest["event_type"] in {"claimed","reclaimed"}:
                    if latest["lease_expires_at_utc"] and latest["lease_expires_at_utc"] > now_text:
                        continue
                attempts = db.execute(
                    """SELECT COUNT(*) FROM provider_evidence_retry_lease_events
                       WHERE provider_id=? AND evidence_kind=? AND event_type IN ('claimed','reclaimed')""",
                    (row["provider_id"], row["evidence_kind"]),
                ).fetchone()[0]
                if attempts >= max_attempts:
                    candidate = db.execute(
                        "SELECT candidate_json FROM provider_candidates WHERE provider_id=?",
                        (row["provider_id"],),
                    ).fetchone()
                    db.execute(
                        """INSERT INTO provider_evidence_retry_events
                           (provider_id,evidence_kind,evidence_url,state,retry_eligible_at_utc,reason_code,recorded_at_utc)
                           VALUES(?,?,?,'blocked',NULL,'maximum_attempts_reached',?)""",
                        (row["provider_id"],row["evidence_kind"],row["evidence_url"],now_text),
                    )
                    continue
                # Rights approval and evidence freshness are checked immediately before leasing.
                def block_retry(reason: str) -> None:
                    db.execute(
                        """INSERT INTO provider_evidence_retry_events
                           (provider_id,evidence_kind,evidence_url,state,retry_eligible_at_utc,reason_code,recorded_at_utc)
                           VALUES(?,?,?,'blocked',NULL,?,?)""",
                        (row["provider_id"],row["evidence_kind"],row["evidence_url"],reason,now_text),
                    )
                review = db.execute(
                    """SELECT decision,reviewer_id,reviewed_at_utc,valid_from_utc,valid_until_utc FROM provider_review_events
                       WHERE provider_id=? ORDER BY event_id DESC LIMIT 1""",
                    (row["provider_id"],),
                ).fetchone()
                if (review is None or review["decision"] != "approved"
                    or not review["valid_from_utc"] or not review["valid_until_utc"]
                    or not (review["valid_from_utc"] <= now_text < review["valid_until_utc"])):
                    block_retry("current_rights_approval_missing_or_expired")
                    continue
                candidate_row = db.execute(
                    "SELECT candidate_json FROM provider_candidates WHERE provider_id=?",
                    (row["provider_id"],),
                ).fetchone()
                candidate = json.loads(candidate_row["candidate_json"])
                expected_url = (candidate["official_api_documentation"]
                                if row["evidence_kind"] == "api_documentation"
                                else candidate["terms_reference"])
                if expected_url != row["evidence_url"]:
                    block_retry("registered_evidence_url_mismatch")
                    continue
                # Re-evaluate all live-capture capability and evidence gates at claim time.
                approval_data = {
                    **candidate, "rights_status": RightsStatus.APPROVED,
                    "approved_by": review["reviewer_id"] if "reviewer_id" in review.keys() else None,
                    "reviewed_at": datetime.fromisoformat(review["reviewed_at_utc"]),
                }
                if not ProviderSourceCandidate(**approval_data).assessment().eligible_for_live_capture:
                    block_retry("provider_capability_or_rights_gate_failed")
                    continue
                fresh = True
                for kind in ("api_documentation", "terms"):
                    check = db.execute(
                        """SELECT outcome,evidence_url,checked_at_utc FROM provider_evidence_checks
                           WHERE provider_id=? AND evidence_kind=? ORDER BY check_id DESC LIMIT 1""",
                        (row["provider_id"],kind),
                    ).fetchone()
                    if check is None or check["outcome"] != "verified_unchanged":
                        fresh = False
                        break
                    expected = (candidate["official_api_documentation"] if kind == "api_documentation"
                                else candidate["terms_reference"])
                    age = (now - datetime.fromisoformat(check["checked_at_utc"])).total_seconds()
                    if check["evidence_url"] != expected or age < 0 or age > 30 * 86400:
                        fresh = False
                        break
                if not fresh:
                    block_retry("provider_evidence_not_fresh")
                    continue
                latest_check = db.execute(
                    """SELECT outcome,evidence_url,checked_at_utc FROM provider_evidence_checks
                       WHERE provider_id=? AND evidence_kind=? ORDER BY check_id DESC LIMIT 1""",
                    (row["provider_id"],row["evidence_kind"]),
                ).fetchone()
                # A failed latest evidence check cannot be retried as if the evidence were unchanged.
                if latest_check is not None and latest_check["outcome"] in {"changed","invalid"}:
                    block_retry("provider_evidence_changed_or_invalid")
                    continue
                token = uuid4().hex
                expired_prior_lease = bool(
                    latest is not None
                    and latest["event_type"] in {"claimed", "reclaimed"}
                    and latest["lease_expires_at_utc"]
                    and latest["lease_expires_at_utc"] <= now_text
                )
                event_type = "reclaimed" if expired_prior_lease else "claimed"
                db.execute(
                    """INSERT INTO provider_evidence_retry_lease_events
                       (retry_event_id,provider_id,evidence_kind,event_type,lease_token,
                        lease_owner,lease_expires_at_utc,reason_code,recorded_at_utc)
                       VALUES(?,?,?,?,?,?,?,?,?)""",
                    (row["retry_event_id"],row["provider_id"],row["evidence_kind"],
                     event_type,token,lease_owner,expires,
                     "expired_lease_reclaimed" if event_type == "reclaimed" else "due_retry_claimed",
                     now_text),
                )
                db.commit()
                return {**dict(row),"lease_token":token,"lease_owner":lease_owner,
                        "lease_expires_at_utc":expires,"attempt_number":attempts+1}
            db.commit()
        return None

    def finish_evidence_retry(
        self, retry_event_id: int, *, lease_token: str, lease_owner: str,
        outcome: str, finished_at_utc: datetime,
    ) -> int:
        """Close a lease with a safe terminal event; tokens are never returned in history."""
        allowed = {"completed","released","blocked","worker_error"}
        if outcome not in allowed:
            raise ValueError("unsupported retry lease outcome")
        timestamp = self._utc(finished_at_utc)
        with closing(self._connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            latest = db.execute(
                """SELECT * FROM provider_evidence_retry_lease_events
                   WHERE retry_event_id=? ORDER BY lease_event_id DESC LIMIT 1""",
                (retry_event_id,),
            ).fetchone()
            if (latest is None or latest["event_type"] not in {"claimed","reclaimed"}
                or latest["lease_token"] != lease_token or latest["lease_owner"] != lease_owner
                or (latest["lease_expires_at_utc"] and latest["lease_expires_at_utc"] <= timestamp)):
                raise ValueError("retry lease is missing, expired, or not owned by this worker")
            cursor = db.execute(
                """INSERT INTO provider_evidence_retry_lease_events
                   (retry_event_id,provider_id,evidence_kind,event_type,lease_token,
                    lease_owner,lease_expires_at_utc,reason_code,recorded_at_utc)
                   VALUES(?,?,?,?,NULL,?,NULL,?,?)""",
                (retry_event_id,latest["provider_id"],latest["evidence_kind"],
                 outcome,lease_owner,"worker_"+outcome,timestamp),
            )
            db.commit()
            return int(cursor.lastrowid)

    def run_one_evidence_retry(
        self, *, now_utc: datetime, lease_owner: str, dispatch,
        lease_seconds: int = 120, max_attempts: int = 5,
        clock=None,
    ) -> dict | None:
        """Dispatch one claimed retry through an injected callback; no default network client."""
        if not callable(dispatch):
            raise ValueError("dispatch must be an injected callable")
        claim = self.claim_due_evidence_retry(
            now_utc=now_utc,lease_owner=lease_owner,
            lease_seconds=lease_seconds,max_attempts=max_attempts,
        )
        if claim is None:
            return None
        try:
            result = dispatch(claim["provider_id"],claim["evidence_kind"],claim["evidence_url"])
            finished_at = clock() if clock is not None else now_utc
            persisted = self.record_evidence_transport_result(
                claim["provider_id"],evidence_kind=claim["evidence_kind"],
                transport=result,checked_at_utc=finished_at,
            )
            terminal = ("completed" if persisted["outcome"] == "verified_unchanged"
                        else "blocked" if persisted["retry_state"] == "blocked"
                        else "released")
            self.finish_evidence_retry(
                claim["retry_event_id"],lease_token=claim["lease_token"],
                lease_owner=lease_owner,outcome=terminal,finished_at_utc=finished_at,
            )
            return {"claim":{k:v for k,v in claim.items() if k != "lease_token"},
                    "result":persisted,"lease_outcome":terminal}
        except Exception as exc:
            # Persist only the exception class, never its message or traceback.
            try:
                self.finish_evidence_retry(
                    claim["retry_event_id"],lease_token=claim["lease_token"],
                    lease_owner=lease_owner,outcome="worker_error",
                    finished_at_utc=clock() if clock is not None else now_utc,
                )
            except ValueError:
                pass
            return {"claim":{k:v for k,v in claim.items() if k != "lease_token"},
                    "result":None,"lease_outcome":"worker_error",
                    "error_code":type(exc).__name__[:80]}

    def evidence_retry_lease_history(self, provider_id: str) -> tuple[dict, ...]:
        with closing(self._connect()) as db:
            rows = db.execute(
                """SELECT lease_event_id,retry_event_id,provider_id,evidence_kind,event_type,
                          lease_owner,lease_expires_at_utc,reason_code,recorded_at_utc
                   FROM provider_evidence_retry_lease_events WHERE provider_id=?
                   ORDER BY lease_event_id""",(provider_id,)
            ).fetchall()
        return tuple(dict(row) for row in rows)

    def record_evidence_transport_result(
        self, provider_id: str, *, evidence_kind: str, transport,
        checked_at_utc: datetime,
    ) -> dict:
        """Persist one transport result, classifier audit and retry state."""
        if transport.probe is None:
            # Deferrals are durable scheduling events, not evidence checks.
            if evidence_kind not in {"api_documentation", "terms"}:
                raise ValueError("evidence kind must be api_documentation or terms")
            retry_at = (
                self._utc(transport.retry_eligible_at_utc)
                if transport.retry_eligible_at_utc else None
            )
            recorded_at = self._utc(checked_at_utc)
            state = "scheduled" if transport.disposition == "deferred" else "blocked"
            if state == "scheduled" and (
                retry_at is None
                or datetime.fromisoformat(retry_at) <= datetime.fromisoformat(recorded_at)
            ):
                raise ValueError("deferred retry must have a future eligibility timestamp")
            with closing(self._connect()) as db:
                db.execute("BEGIN IMMEDIATE")
                row = db.execute(
                    "SELECT candidate_json FROM provider_candidates WHERE provider_id=?",
                    (provider_id,),
                ).fetchone()
                if row is None:
                    raise KeyError("provider candidate has not been discovered")
                candidate = json.loads(row["candidate_json"])
                evidence_url = (
                    candidate["official_api_documentation"]
                    if evidence_kind == "api_documentation" else candidate["terms_reference"]
                )
                db.execute(
                    """INSERT INTO provider_evidence_retry_events
                       (provider_id,evidence_kind,evidence_url,state,retry_eligible_at_utc,reason_code,recorded_at_utc)
                       VALUES(?,?,?,?,?,?,?)""",
                    (provider_id,evidence_kind,evidence_url,state,retry_at,
                     transport.safe_code or transport.disposition,recorded_at),
                )
                db.commit()
            return {
                "provider_id": provider_id, "evidence_kind": evidence_kind,
                "outcome": transport.disposition, "retry_state": state,
                "retry_eligible_at_utc": retry_at,
                "failure_code": transport.safe_code,
            }
        result = self.record_automated_evidence_verification(
            provider_id, evidence_kind=evidence_kind, probe=transport.probe,
            checked_at_utc=checked_at_utc,
            retry_eligible_at_utc=transport.retry_eligible_at_utc,
        )
        return {**result, "transport_disposition": transport.disposition}

    def evidence_baseline_history(self, provider_id: str) -> tuple[dict, ...]:
        with closing(self._connect()) as db:
            rows = db.execute("SELECT * FROM provider_evidence_baselines WHERE provider_id=? ORDER BY baseline_id", (provider_id,)).fetchall()
        return tuple(dict(row) for row in rows)

    def automated_evidence_verification_history(self, provider_id: str) -> tuple[dict, ...]:
        with closing(self._connect()) as db:
            rows = db.execute("SELECT * FROM provider_evidence_verification_events WHERE provider_id=? ORDER BY verification_id", (provider_id,)).fetchall()
        return tuple(dict(row) for row in rows)

    def record_evidence_check(
        self, provider_id: str, *, evidence_kind: str, evidence_url: str,
        outcome: str, reviewer_id: str, notes: str, checked_at_utc: datetime,
    ) -> int:
        """Append a manually verified evidence observation; never renew approval."""
        from urllib.parse import urlparse
        if evidence_kind not in {"api_documentation", "terms"}:
            raise ValueError("evidence kind must be api_documentation or terms")
        parsed = urlparse(evidence_url)
        if parsed.scheme != "https" or not parsed.netloc:
            raise ValueError("evidence URL must be HTTPS")
        if outcome not in {"verified_unchanged", "changed", "unavailable", "invalid"}:
            raise ValueError("unsupported evidence check outcome")
        if not reviewer_id.strip() or not notes.strip():
            raise ValueError("reviewer identity and notes are required")
        timestamp = self._utc(checked_at_utc)
        with closing(self._connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            candidate = db.execute(
                "SELECT candidate_json FROM provider_candidates WHERE provider_id=?",
                (provider_id,),
            ).fetchone()
            if candidate is None:
                raise KeyError("provider candidate has not been discovered")
            data = json.loads(candidate["candidate_json"])
            expected = (
                data["official_api_documentation"]
                if evidence_kind == "api_documentation" else data["terms_reference"]
            )
            if evidence_url != expected:
                raise ValueError("evidence URL must match the registered candidate reference")
            cursor = db.execute(
                """INSERT INTO provider_evidence_checks
                   (provider_id,evidence_kind,evidence_url,outcome,checked_at_utc,reviewer_id,notes)
                   VALUES(?,?,?,?,?,?,?)""",
                (provider_id,evidence_kind,evidence_url,outcome,timestamp,reviewer_id,notes),
            )
            db.commit()
            return int(cursor.lastrowid)

    def evidence_check_history(self, provider_id: str) -> tuple[dict, ...]:
        with closing(self._connect()) as db:
            rows = db.execute(
                """SELECT * FROM provider_evidence_checks
                   WHERE provider_id=? ORDER BY check_id""", (provider_id,)
            ).fetchall()
        return tuple({
            "check_id": row["check_id"], "provider_id": row["provider_id"],
            "evidence_kind": row["evidence_kind"], "evidence_url": row["evidence_url"],
            "outcome": row["outcome"], "checked_at_utc": row["checked_at_utc"],
            "reviewer_id": row["reviewer_id"], "notes": row["notes"],
        } for row in rows)

    def evidence_freshness(
        self, provider_id: str, *, now_utc: datetime, max_age_days: int = 30,
    ) -> dict:
        if not isinstance(max_age_days, int) or max_age_days <= 0:
            raise ValueError("max_age_days must be a positive integer")
        now = datetime.fromisoformat(self._utc(now_utc))
        history = self.evidence_check_history(provider_id)
        result = {}
        for kind in ("api_documentation", "terms"):
            latest = next((item for item in reversed(history)
                           if item["evidence_kind"] == kind), None)
            if latest is None:
                result[kind] = {"status": "not_checked", "eligible": False}
                continue
            checked = datetime.fromisoformat(latest["checked_at_utc"])
            age_days = (now - checked).total_seconds() / 86400
            if age_days < 0:
                status = "invalid_future_timestamp"
            elif latest["outcome"] != "verified_unchanged":
                status = latest["outcome"]
            elif age_days > max_age_days:
                status = "stale"
            else:
                status = "fresh"
            result[kind] = {
                "status": status, "eligible": status == "fresh",
                "age_days": age_days, "check_id": latest["check_id"],
                "checked_at_utc": latest["checked_at_utc"],
            }
        result["eligible"] = all(result[kind]["eligible"] for kind in ("api_documentation", "terms"))
        return result

    def review_identity_match(
        self, left_provider_id: str, right_provider_id: str, *, decision: str,
        reviewer_id: str, reason: str, evidence_references: tuple[str, ...],
        reviewed_at_utc: datetime,
    ) -> int:
        """Append a human identity decision; never merge or authorize either feed."""
        allowed = {"same_entity", "distinct_entities", "inconclusive"}
        if decision not in allowed:
            raise ValueError("identity decision must be same_entity, distinct_entities, or inconclusive")
        if not left_provider_id.strip() or not right_provider_id.strip():
            raise ValueError("both provider IDs are required")
        if not reviewer_id.strip() or not reason.strip():
            raise ValueError("reviewer identity and reason are required")
        if not evidence_references or any(not ref.strip() for ref in evidence_references):
            raise ValueError("at least one evidence reference is required")
        if left_provider_id == right_provider_id:
            raise ValueError("identity review requires two distinct provider IDs")
        left, right = sorted((left_provider_id, right_provider_id))
        timestamp = self._utc(reviewed_at_utc)
        with closing(self._connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            for provider_id in (left, right):
                if db.execute(
                    "SELECT 1 FROM provider_candidates WHERE provider_id=?", (provider_id,)
                ).fetchone() is None:
                    raise KeyError("both provider candidates must already exist")
            cursor = db.execute(
                """INSERT INTO provider_identity_review_events
                   (left_provider_id,right_provider_id,decision,reviewer_id,reason,
                    evidence_references_json,reviewed_at_utc)
                   VALUES(?,?,?,?,?,?,?)""",
                (left, right, decision, reviewer_id, reason,
                 json.dumps(evidence_references, separators=(",", ":")), timestamp),
            )
            db.commit()
            return int(cursor.lastrowid)

    def identity_review_history(
        self, left_provider_id: str | None = None, right_provider_id: str | None = None,
    ) -> tuple[dict, ...]:
        with closing(self._connect()) as db:
            if left_provider_id is None and right_provider_id is None:
                rows = db.execute(
                    "SELECT * FROM provider_identity_review_events ORDER BY event_id"
                ).fetchall()
            else:
                rows = db.execute(
                    """SELECT * FROM provider_identity_review_events
                       WHERE (? IS NULL OR left_provider_id=? OR right_provider_id=?)
                         AND (? IS NULL OR left_provider_id=? OR right_provider_id=?)
                       ORDER BY event_id""",
                    (left_provider_id, left_provider_id, left_provider_id,
                     right_provider_id, right_provider_id, right_provider_id),
                ).fetchall()
        return tuple({
            "event_id": row["event_id"],
            "left_provider_id": row["left_provider_id"],
            "right_provider_id": row["right_provider_id"],
            "decision": row["decision"],
            "reviewer_id": row["reviewer_id"],
            "reason": row["reason"],
            "evidence_references": tuple(json.loads(row["evidence_references_json"])),
            "reviewed_at_utc": row["reviewed_at_utc"],
        } for row in rows)

    def get_candidate(self, provider_id: str) -> dict | None:
        with closing(self._connect()) as db:
            candidate = db.execute(
                "SELECT * FROM provider_candidates WHERE provider_id=?", (provider_id,)
            ).fetchone()
            if candidate is None:
                return None
            event = db.execute(
                """SELECT * FROM provider_review_events WHERE provider_id=?
                   ORDER BY event_id DESC LIMIT 1""", (provider_id,)
            ).fetchone()
        data = json.loads(candidate["candidate_json"])
        is_approved = event is not None and event["decision"] == "approved"
        now_utc = datetime.now(timezone.utc)
        active_approval = bool(
            is_approved and event["valid_from_utc"] and event["valid_until_utc"]
            and event["valid_from_utc"] <= now_utc.isoformat()
            and now_utc.isoformat() < event["valid_until_utc"]
        )
        data["current_decision"] = (
            "approved" if active_approval else "expired" if is_approved else event["decision"] if event else "unreviewed"
        )
        data["reviewer_id"] = event["reviewer_id"] if event else None
        data["reviewed_at_utc"] = event["reviewed_at_utc"] if event else None
        is_approved = active_approval
        candidate_data = {
            key: data[key] for key in ProviderSourceCandidate.__dataclass_fields__
        }
        candidate_data["rights_status"] = RightsStatus.APPROVED if is_approved else RightsStatus.UNREVIEWED
        candidate_data["approved_by"] = event["reviewer_id"] if is_approved else None
        candidate_data["reviewed_at"] = (
            datetime.fromisoformat(event["reviewed_at_utc"]) if is_approved else None
        )
        data["assessment"] = ProviderSourceCandidate(**candidate_data).assessment()
        freshness = self.evidence_freshness(provider_id, now_utc=now_utc)
        data["evidence_freshness"] = freshness
        if data["current_decision"] == "approved" and not freshness["eligible"]:
            data["current_decision"] = "approved_evidence_not_fresh"
        return data

    def review_history(self, provider_id: str) -> tuple[dict, ...]:
        with closing(self._connect()) as db:
            rows = db.execute(
                "SELECT * FROM provider_review_events WHERE provider_id=? ORDER BY event_id",
                (provider_id,),
            ).fetchall()
        return tuple({
            "event_id": row["event_id"], "decision": row["decision"],
            "reviewer_id": row["reviewer_id"], "reason": row["reason"],
            "evidence_references": tuple(json.loads(row["evidence_references_json"])),
            "reviewed_at_utc": row["reviewed_at_utc"],
            "valid_from_utc": row["valid_from_utc"],
            "valid_until_utc": row["valid_until_utc"],
        } for row in rows)

    def eligible_providers(
        self, *, purpose: str, now_utc: datetime
    ) -> tuple[str, ...]:
        """Return providers with a current, explicitly bounded approval."""
        if purpose not in {"live_capture", "historical_benchmark"}:
            raise ValueError("unknown provider eligibility purpose")
        now = self._utc(now_utc)
        with closing(self._connect()) as db:
            rows = db.execute("""
                SELECT c.provider_id, c.candidate_json, e.decision,
                       e.reviewer_id, e.reviewed_at_utc, e.valid_from_utc, e.valid_until_utc
                FROM provider_candidates c
                LEFT JOIN provider_review_events e ON e.event_id = (
                    SELECT MAX(latest.event_id) FROM provider_review_events latest
                    WHERE latest.provider_id=c.provider_id
                )
            """).fetchall()
        eligible = []
        for row in rows:
            if row["decision"] != "approved":
                continue
            if not row["valid_from_utc"] or not row["valid_until_utc"]:
                continue
            if not (row["valid_from_utc"] <= now < row["valid_until_utc"]):
                continue
            candidate = json.loads(row["candidate_json"])
            assessment = ProviderSourceCandidate(**{
                **candidate, "rights_status": RightsStatus.APPROVED,
                "approved_by": row["reviewer_id"],
                "reviewed_at": datetime.fromisoformat(row["reviewed_at_utc"])
            }).assessment()
            allowed = (
                assessment.eligible_for_live_capture
                if purpose == "live_capture"
                else assessment.eligible_for_historical_benchmark
            )
            if allowed:
                freshness = self.evidence_freshness(row["provider_id"], now_utc=now_utc)
                if freshness["eligible"]:
                    eligible.append(row["provider_id"])
        return tuple(sorted(eligible))

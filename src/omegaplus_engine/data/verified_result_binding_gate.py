"""Fail-closed bridge from prospective poll evidence to verified fixture results.

This is a verification gate only. It does not authorize research training or
infer provider publication time from collector timestamps.
"""
from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from omegaplus_engine.data.result_evidence import VerifiedResultPayload
from omegaplus_engine.data.result_poll_ledger import ResultPollLedger


@dataclass(frozen=True, slots=True)
class ReviewedFixtureBinding:
    provider_id: str
    provider_fixture_id: str
    canonical_fixture_id: str
    status: str
    reviewed_by: str
    reviewed_at_utc: str
    revision: int


@dataclass(frozen=True, slots=True)
class VerifiedResultGateDecision:
    gate_passed: bool
    reason_code: str
    canonical_fixture_id: str | None
    payload_sha256: str | None
    verified_at_utc: datetime | None
    research_eligible: bool = False
    observed_response_received_at_utc: datetime | None = None


class ProviderFixtureBindingRegistry:
    """Append-only, revisioned review registry for provider-to-canonical IDs."""

    def __init__(self, database: str | Path):
        self.database = str(database)
        with self._connect() as db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS provider_fixture_bindings (
                    provider_id TEXT NOT NULL,
                    provider_fixture_id TEXT NOT NULL,
                    revision INTEGER NOT NULL CHECK(revision > 0),
                    canonical_fixture_id TEXT NOT NULL,
                    status TEXT NOT NULL CHECK(status IN ('active', 'inactive')),
                    reviewed_by TEXT NOT NULL,
                    reviewed_at_utc TEXT NOT NULL,
                    PRIMARY KEY(provider_id, provider_fixture_id, revision)
                )
            """)
            db.execute("""
                CREATE TRIGGER IF NOT EXISTS provider_fixture_bindings_no_update
                BEFORE UPDATE ON provider_fixture_bindings BEGIN
                    SELECT RAISE(ABORT, 'fixture binding history is append-only');
                END
            """)
            db.execute("""
                CREATE TRIGGER IF NOT EXISTS provider_fixture_bindings_no_delete
                BEFORE DELETE ON provider_fixture_bindings BEGIN
                    SELECT RAISE(ABORT, 'fixture binding history is append-only');
                END
            """)

    def _connect(self):
        db = sqlite3.connect(self.database, timeout=10)
        db.row_factory = sqlite3.Row
        return db

    def review(
        self, *, provider_id: str, provider_fixture_id: str,
        canonical_fixture_id: str, status: str, reviewed_by: str,
        reviewed_at_utc: datetime,
    ) -> ReviewedFixtureBinding:
        fields = (provider_id, provider_fixture_id, canonical_fixture_id, reviewed_by)
        if any(not isinstance(x, str) or not x.strip() for x in fields):
            raise ValueError("binding identifiers and reviewer must be non-empty")
        if status not in {"active", "inactive"}:
            raise ValueError("status must be active or inactive")
        if not isinstance(reviewed_at_utc, datetime) or reviewed_at_utc.tzinfo is None or reviewed_at_utc.utcoffset() is None:
            raise ValueError("reviewed_at_utc must be timezone-aware")
        stamp = reviewed_at_utc.astimezone(timezone.utc).isoformat()
        with self._connect() as db:
            row = db.execute(
                """SELECT MAX(revision) AS revision FROM provider_fixture_bindings
                   WHERE provider_id=? AND provider_fixture_id=?""",
                (provider_id.strip(), provider_fixture_id.strip()),
            ).fetchone()
            revision = (row["revision"] or 0) + 1
            db.execute(
                "INSERT INTO provider_fixture_bindings VALUES (?,?,?,?,?,?,?)",
                (provider_id.strip(), provider_fixture_id.strip(), revision,
                 canonical_fixture_id.strip(), status, reviewed_by.strip(), stamp),
            )
        return ReviewedFixtureBinding(
            provider_id.strip(), provider_fixture_id.strip(),
            canonical_fixture_id.strip(), status, reviewed_by.strip(), stamp, revision,
        )

    def get_current(self, provider_id: str, provider_fixture_id: str):
        with self._connect() as db:
            row = db.execute(
                """SELECT * FROM provider_fixture_bindings
                   WHERE provider_id=? AND provider_fixture_id=?
                   ORDER BY revision DESC LIMIT 1""",
                (provider_id, provider_fixture_id),
            ).fetchone()
        return ReviewedFixtureBinding(**dict(row)) if row else None


def verify_prospective_result_binding(
    *, ledger: ResultPollLedger, registry: ProviderFixtureBindingRegistry,
    provider_id: str, requested_provider_fixture_id: str,
    returned_provider_fixture_id: str, verified_payload: VerifiedResultPayload,
    cutoff_utc: datetime,
) -> VerifiedResultGateDecision:
    """Verify transport, identity, reviewed binding and signed payload evidence."""
    from omegaplus_engine.data.prospective_result_eligibility import (
        evaluate_ledger_observed_result_cutoff,
    )

    def reject(reason, canonical=None, digest=None, verified_at=None):
        return VerifiedResultGateDecision(False, reason, canonical, digest, verified_at)

    if not isinstance(ledger, ResultPollLedger) or not isinstance(registry, ProviderFixtureBindingRegistry):
        raise TypeError("ledger and registry must be their concrete evidence stores")
    if requested_provider_fixture_id != returned_provider_fixture_id:
        return reject("provider_fixture_identity_mismatch")
    if not isinstance(verified_payload, VerifiedResultPayload):
        return reject("result_signature_not_verified")
    if verified_payload.source_id != provider_id:
        return reject("provider_source_identity_mismatch")
    try:
        payload_document = json.loads(verified_payload.raw_body)
    except (TypeError, UnicodeDecodeError, json.JSONDecodeError):
        return reject("provider_payload_not_parseable")
    if not isinstance(payload_document, dict) or payload_document.get("fixture_id") != returned_provider_fixture_id:
        return reject("payload_fixture_identity_mismatch")
    if not isinstance(cutoff_utc, datetime) or cutoff_utc.tzinfo is None or cutoff_utc.utcoffset() is None:
        return reject("invalid_cutoff_timestamp")

    binding = registry.get_current(provider_id, requested_provider_fixture_id)
    if binding is None:
        return reject("canonical_binding_missing")
    if binding.status != "active":
        return reject("canonical_binding_inactive", binding.canonical_fixture_id)
    if not binding.reviewed_by.strip() or binding.revision < 1:
        return reject("canonical_binding_not_reviewed", binding.canonical_fixture_id)

    attempts = ledger.attempts(provider_id, requested_provider_fixture_id)
    payload_status = payload_document.get("status")
    if payload_status not in {"completed", "corrected"}:
        return reject("signed_payload_result_state_invalid", binding.canonical_fixture_id)
    payload_matches = [
        row for row in attempts
        if row.get("collection_kind") == "prospective"
        and row.get("canonical_fixture_id") == binding.canonical_fixture_id
        and row.get("raw_payload_sha256") == verified_payload.sha256
        and row.get("raw_payload") == verified_payload.raw_body
    ]
    if not payload_matches:
        return reject("prospective_payload_provenance_mismatch", binding.canonical_fixture_id)
    signature_bound_matches = []
    for row in payload_matches:
        try:
            provenance = json.loads(row["provenance_json"])
        except (TypeError, ValueError, KeyError):
            continue
        if (
            isinstance(provenance, dict)
            and provenance.get("signature_key_id") == verified_payload.key_id
            and provenance.get("signature_timestamp") == verified_payload.timestamp
            and provenance.get("signature_sha256") == verified_payload.signature_sha256
        ):
            signature_bound_matches.append(row)
    if not signature_bound_matches:
        return reject("verified_signature_provenance_mismatch", binding.canonical_fixture_id,
                      verified_payload.sha256, verified_payload.verified_at_utc)
    matching = [
        row for row in signature_bound_matches
        if row.get("result_state") == payload_status
        and isinstance(row.get("http_status"), int)
        and not isinstance(row.get("http_status"), bool)
        and 200 <= row["http_status"] <= 299
    ]
    if not matching:
        return reject("signed_payload_poll_state_mismatch", binding.canonical_fixture_id,
                      verified_payload.sha256, verified_payload.verified_at_utc)
    cutoff_time = cutoff_utc.astimezone(timezone.utc)
    try:
        reviewed_at = datetime.fromisoformat(
            binding.reviewed_at_utc.replace("Z", "+00:00")
        )
        if reviewed_at.tzinfo is None or reviewed_at.utcoffset() is None:
            raise ValueError("binding review timestamp must be timezone-aware")
        reviewed_at = reviewed_at.astimezone(timezone.utc)
        matching_by_cutoff = [
            row for row in matching
            if datetime.fromisoformat(
                row["response_received_at_utc"].replace("Z", "+00:00")
            ).astimezone(timezone.utc) <= cutoff_time
        ]
        matching_after_review = [
            row for row in matching_by_cutoff
            if datetime.fromisoformat(
                row["response_received_at_utc"].replace("Z", "+00:00")
            ).astimezone(timezone.utc) >= reviewed_at
        ]
    except (TypeError, ValueError, AttributeError):
        return reject("canonical_binding_review_timestamp_invalid", binding.canonical_fixture_id)
    if matching_by_cutoff and not matching_after_review:
        return reject("canonical_binding_review_postdates_observation", binding.canonical_fixture_id)
    cutoff = evaluate_ledger_observed_result_cutoff(
        ledger, provider_id=provider_id,
        provider_fixture_id=requested_provider_fixture_id, cutoff_utc=cutoff_utc,
    )
    if not cutoff.gate_passed or not matching_after_review:
        return reject("prospective_observation_cutoff_failed", binding.canonical_fixture_id,
                      verified_payload.sha256, verified_payload.verified_at_utc)

    selected_observation_at = None
    for row in matching_after_review:
        try:
            provenance = json.loads(row["provenance_json"])
            observed_at = datetime.fromisoformat(
                row["response_received_at_utc"].replace("Z", "+00:00")
            )
        except (TypeError, ValueError, KeyError, AttributeError):
            continue
        if (
            isinstance(provenance, dict) and provenance
            and observed_at.tzinfo is not None and observed_at.utcoffset() is not None
        ):
            selected_observation_at = observed_at.astimezone(timezone.utc)
            break
    if selected_observation_at is None:
        return reject("poll_provenance_missing", binding.canonical_fixture_id)
    return VerifiedResultGateDecision(
        True, "verified_result_bound_to_reviewed_fixture",
        binding.canonical_fixture_id, verified_payload.sha256,
        verified_payload.verified_at_utc, False, selected_observation_at,
    )

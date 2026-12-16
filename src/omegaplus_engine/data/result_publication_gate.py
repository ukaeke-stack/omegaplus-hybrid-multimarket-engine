"""Fail-closed gate for publishing verified football result records."""
from __future__ import annotations

from dataclasses import replace
from datetime import datetime
from typing import Iterable, Mapping

from omegaplus_engine.data.conflict_review_queue import ConflictReviewQueue
from omegaplus_engine.data.observation_reconciliation import (
    ObservationConflict,
    detect_observation_conflicts,
)
from omegaplus_engine.data.observation_store import MatchObservation
from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.data.results_verification import (
    ResultSourceTrustPolicy,
    VerifiedResultConsensus,
    reconcile_result_sources,
)


class ResultPublicationBlocked(ValueError):
    """Raised when evidence is insufficient or an unresolved conflict exists."""


def verify_result_for_publication(
    records: Iterable[MatchRecord],
    *,
    canonical_match_id: str,
    approved_canonical_ids: Mapping[tuple[str, str], str],
    observations: Iterable[MatchObservation],
    trust_policy: ResultSourceTrustPolicy,
    conflict_queue: ConflictReviewQueue,
    checked_at_utc: datetime,
) -> VerifiedResultConsensus:
    """Return consensus only when identity, provenance and conflict gates pass.

    Provider match identifiers must be explicitly crosswalked to the requested
    canonical match. Every supplied result record must be from a trusted,
    distinct source. Current observation disagreements are persisted for human
    review and block publication unless their exact immutable finding has an
    explicit resolved decision. The final consensus still requires all
    independent result records to agree; a review decision cannot override it.
    """
    if not isinstance(canonical_match_id, str) or not canonical_match_id.strip():
        raise ValueError("canonical_match_id must be non-empty")
    canonical_match_id = canonical_match_id.strip()
    if not isinstance(conflict_queue, ConflictReviewQueue):
        raise ValueError("conflict_queue must be a ConflictReviewQueue")
    if not isinstance(trust_policy, ResultSourceTrustPolicy):
        raise ValueError("trust_policy must be a ResultSourceTrustPolicy")
    if not isinstance(approved_canonical_ids, Mapping):
        raise ValueError("approved_canonical_ids must be a mapping")
    if not isinstance(checked_at_utc, datetime) or checked_at_utc.tzinfo is None or checked_at_utc.utcoffset() is None:
        raise ValueError("checked_at_utc must be timezone-aware")

    rows = tuple(records)
    if not rows:
        raise ResultPublicationBlocked("no result records supplied")
    normalized: list[MatchRecord] = []
    seen_sources: set[str] = set()
    for index, record in enumerate(rows):
        if not isinstance(record, MatchRecord):
            raise ValueError(f"records[{index}] must be a MatchRecord")
        source = record.source.strip() if isinstance(record.source, str) else ""
        provider_match_id = record.match_id.strip() if isinstance(record.match_id, str) else ""
        if not source or not provider_match_id:
            raise ResultPublicationBlocked(f"records[{index}] lacks source or provider match identity")
        if source in seen_sources:
            raise ResultPublicationBlocked(f"duplicate result source: {source}")
        seen_sources.add(source)
        mapped = approved_canonical_ids.get((source, provider_match_id))
        if mapped != canonical_match_id:
            raise ResultPublicationBlocked(
                f"result identity is not approved for canonical match {canonical_match_id}: {source}/{provider_match_id}"
            )
        normalized.append(replace(record, match_id=canonical_match_id))

    if not seen_sources.issubset(trust_policy.trusted_source_ids):
        untrusted = sorted(seen_sources - trust_policy.trusted_source_ids)
        raise ResultPublicationBlocked(f"untrusted result sources: {', '.join(untrusted)}")

    observation_rows = tuple(observations)
    for index, observation in enumerate(observation_rows):
        if not isinstance(observation, MatchObservation):
            raise ValueError(f"observations[{index}] must be a MatchObservation")
        if observation.entity_type == "result":
            mapped = approved_canonical_ids.get((observation.source_id, observation.external_match_id))
            if mapped != canonical_match_id:
                raise ResultPublicationBlocked(
                    f"result observation lacks approved canonical identity: {observation.source_id}/{observation.external_match_id}"
                )

    findings = detect_observation_conflicts(
        observation_rows, approved_canonical_ids=approved_canonical_ids
    )
    current_findings = [
        finding for finding in findings
        if finding.canonical_match_id == canonical_match_id
    ]
    for finding in current_findings:
        conflict_queue.record(finding, detected_at_utc=checked_at_utc)

    # A reviewer decision is not a source-data correction. Even a resolved
    # historical case remains a publication blocker while the same disagreement
    # is still present in the latest source observations.
    if current_findings:
        fields = sorted({finding.field for finding in current_findings})
        raise ResultPublicationBlocked(
            "current source observations still disagree: " + ", ".join(fields)
        )

    latest_by_identity: dict[tuple[str, str], MatchObservation] = {}
    for observation in observation_rows:
        if observation.entity_type != "result":
            continue
        identity = (observation.source_id, observation.external_match_id)
        previous = latest_by_identity.get(identity)
        if previous is None or (observation.observed_at_utc, observation.observation_id) > (previous.observed_at_utc, previous.observation_id):
            latest_by_identity[identity] = observation

    for record in rows:
        identity = (record.source.strip(), record.match_id.strip())
        observation = latest_by_identity.get(identity)
        if observation is None:
            raise ResultPublicationBlocked(
                f"missing source-attributed result observation: {identity[0]}/{identity[1]}"
            )
        payload = observation.payload
        if payload.get("status") not in {"finished", "completed"}:
            raise ResultPublicationBlocked(f"result observation is not marked finished: {identity[0]}")
        if payload.get("home_goals") != record.home_goals or payload.get("away_goals") != record.away_goals:
            raise ResultPublicationBlocked(
                f"result record does not match its source observation: {identity[0]}"
            )

    blocking = [
        item for item in conflict_queue.list_conflicts(blocking_only=True)
        if item["snapshot"]["canonical_match_id"] == canonical_match_id
    ]
    if blocking:
        fields = sorted({item["snapshot"]["field"] for item in blocking})
        raise ResultPublicationBlocked(
            "unresolved observation conflicts block publication: " + ", ".join(fields)
        )

    try:
        return reconcile_result_sources(normalized, trust_policy)
    except ValueError as exc:
        raise ResultPublicationBlocked(f"independent result evidence failed consensus: {exc}") from exc

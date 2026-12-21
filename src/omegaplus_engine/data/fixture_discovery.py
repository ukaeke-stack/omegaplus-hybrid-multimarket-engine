"""Convert persisted provider fixture observations into unapproved review proposals."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Iterable

from omegaplus_engine.data.api_football_result_poller import PROVIDER_ID
from omegaplus_engine.data.fixture_candidate_registry import FixtureCandidateRegistry


SCHEDULED_STATUSES = frozenset({"NS", "TBD"})


def propose_fixture_observations(
    observations: Iterable[dict[str, object]],
    registry: FixtureCandidateRegistry,
    *,
    provider_id: str = PROVIDER_ID,
    observed_after_utc: datetime | None = None,
) -> dict[str, int]:
    """Queue scheduled observations; never create or approve canonical bindings.

    Only exact provider IDs and persisted observation fingerprints are used.
    Team names and kickoff are descriptive evidence, not identity-matching keys.
    """
    if observed_after_utc is not None and (
        observed_after_utc.tzinfo is None or observed_after_utc.utcoffset() is None
    ):
        raise ValueError("observed_after_utc must be timezone-aware")
    threshold = (
        observed_after_utc.astimezone(timezone.utc).isoformat()
        if observed_after_utc is not None else None
    )
    proposed = skipped = 0
    for row in observations:
        if not isinstance(row, dict):
            raise ValueError("each fixture observation must be an object")
        required = (
            "fixture_id", "kickoff_utc", "competition", "home_team", "away_team",
            "status", "source", "retrieved_at_utc", "fingerprint",
        )
        if any(key not in row for key in required):
            raise ValueError("fixture observation is missing required evidence fields")
        fixture_id = row["fixture_id"]
        source = row["source"]
        status = row["status"]
        if (
            source != "api-football"
            or not isinstance(fixture_id, str)
            or not fixture_id.startswith("api-football:")
        ):
            skipped += 1
            continue
        if status not in SCHEDULED_STATUSES:
            skipped += 1
            continue
        provider_fixture_id = fixture_id.removeprefix("api-football:")
        if not provider_fixture_id.isdigit() or int(provider_fixture_id) <= 0:
            skipped += 1
            continue
        retrieved = datetime.fromisoformat(
            str(row["retrieved_at_utc"]).replace("Z", "+00:00")
        )
        if retrieved.tzinfo is None or retrieved.utcoffset() is None:
            raise ValueError("observation retrieval timestamp must include a timezone")
        if threshold is not None and retrieved.astimezone(timezone.utc).isoformat() < threshold:
            skipped += 1
            continue
        registry.propose(
            provider_id=provider_id,
            provider_fixture_id=provider_fixture_id,
            kickoff_utc=str(row["kickoff_utc"]),
            competition=str(row["competition"]),
            home_team=str(row["home_team"]),
            away_team=str(row["away_team"]),
            provider_status=str(status),
            source=str(source),
            evidence_fingerprint=str(row["fingerprint"]),
            observed_at_utc=str(row["retrieved_at_utc"]),
        )
        proposed += 1
    return {"proposals_submitted": proposed, "observations_skipped": skipped}

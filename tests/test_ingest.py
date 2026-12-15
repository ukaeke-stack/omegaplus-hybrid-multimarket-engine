from datetime import timezone

import pytest

from omegaplus_engine.data.ingest import parse_match_rows


def row(**overrides):
    values = {
        "match_id": "provider-001",
        "kickoff_utc": "2025-08-01T15:00:00Z",
        "competition": "Example League",
        "home_team": "Home FC",
        "away_team": "Away FC",
        "home_goals": "2",
        "away_goals": "1",
        "source": "provider-export",
        "retrieved_at_utc": "2025-08-02T00:00:00Z",
    }
    values.update(overrides)
    return values


def test_parse_normalizes_timestamps_and_derives_over_25():
    match = parse_match_rows([row()])[0]
    assert match.kickoff_utc.tzinfo == timezone.utc
    assert match.over_2_5 is True


def test_rejects_duplicate_match_ids():
    with pytest.raises(ValueError, match="duplicate match_id"):
        parse_match_rows([row(), row()])


def test_rejects_naive_timestamp():
    with pytest.raises(ValueError, match="must include a timezone"):
        parse_match_rows([row(kickoff_utc="2025-08-01T15:00:00")])


def test_rejects_negative_score():
    with pytest.raises(ValueError, match="cannot be negative"):
        parse_match_rows([row(home_goals="-1")])


def test_rejects_retrieval_before_kickoff():
    with pytest.raises(ValueError, match="precedes kickoff"):
        parse_match_rows([row(retrieved_at_utc="2025-07-31T00:00:00Z")])

from datetime import datetime, timedelta
from omegaplus_engine.data.result_availability_evidence import ResultAvailabilityEvidence


def availability_evidence(**overrides):
    observed = datetime(2025, 8, 1, 18, tzinfo=timezone.utc)
    retrieved = observed + timedelta(minutes=2)
    values = dict(
        evidence_id="ingest-ev-1", match_id="provider-001",
        source_name="official match centre",
        canonical_url="https://example.org/match/provider-001",
        observed_at_utc=observed, timestamp_kind="exact_publication",
        retrieved_at_utc=retrieved, raw_evidence_ref="archive://match/provider-001",
        raw_sha256="b" * 64, parser_version="test-parser-1",
        licence_basis="documented public source",
        adjudication_status="accepted", adjudicated_by="reviewer",
        adjudicated_at_utc=retrieved + timedelta(minutes=1),
        licence_status="approved", licence_reference="licence-review:case-1",
        licence_reviewed_by="licence-reviewer",
        licence_reviewed_at_utc=retrieved + timedelta(minutes=2),
    )
    values.update(overrides)
    return ResultAvailabilityEvidence(**values)


def test_ingestion_populates_availability_only_from_adjudicated_evidence():
    evidence = availability_evidence()
    match = parse_match_rows([row()], availability_evidence=[evidence])[0]
    assert match.result_available_at_utc == evidence.observed_at_utc
    assert match.result_availability_evidence_ids == (evidence.evidence_id,)


def test_ingestion_rejects_bare_csv_availability_timestamp():
    with pytest.raises(ValueError, match="cannot be supplied as a bare CSV value"):
        parse_match_rows([row(result_available_at_utc="2025-08-01T18:00:00Z")])


def test_ingestion_leaves_availability_unknown_without_evidence():
    match = parse_match_rows([row()])[0]
    assert match.result_available_at_utc is None


def test_ingestion_fails_closed_when_evidence_conflicts():
    conflict = availability_evidence(adjudication_status="conflict",
                                     adjudicated_by=None, adjudicated_at_utc=None)
    with pytest.raises(ValueError, match="conflicting result-availability"):
        parse_match_rows([row()], availability_evidence=[conflict])


def test_ingestion_ignores_evidence_for_other_match_ids():
    evidence = availability_evidence(match_id="different-match")
    match = parse_match_rows([row()], availability_evidence=[evidence])[0]
    assert match.result_available_at_utc is None

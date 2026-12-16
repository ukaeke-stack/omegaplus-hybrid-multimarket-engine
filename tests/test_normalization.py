import csv
import json
from datetime import datetime, timezone

import pytest

from omegaplus_engine.data.normalization import normalize_captured_observations
from omegaplus_engine.data.observation_ledger import ObservationLedger


UTC = timezone.utc
OBSERVED = datetime(2026, 12, 16, 7, 0, tzinfo=UTC)
VALID_FROM = datetime(2026, 12, 16, 6, 0, tzinfo=UTC)
VALID_UNTIL = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)


def append_observation(ledger, record_id, document, *, authorized=True, observed_at=OBSERVED):
    provenance = {}
    if authorized:
        provenance = {
            "approval_reference": "provider-approval-01",
            "rights_review_reference": "data-rights-review-01",
            "authorization_valid_from_utc": VALID_FROM,
            "authorization_valid_until_utc": VALID_UNTIL,
        }
    return ledger.append_observation(
        source_name="licensed-feed",
        source_record_id=record_id,
        observed_at_utc=observed_at,
        collector_version="capture-v1",
        source_endpoint="https://feed.example/v1/data",
        raw_payload=json.dumps(document).encode("utf-8"),
        response_status=200,
        response_headers={"Content-Type": "application/json"},
        **provenance,
    )


def mapping_file(tmp_path, kind):
    path = tmp_path / f"{kind}-mapping.json"
    if kind == "fixtures":
        fields = {
            "fixture_id": "id", "kickoff_utc": "utcDate",
            "competition": "competition.name", "home_team": "homeTeam.name",
            "away_team": "awayTeam.name", "status": "status",
        }
    else:
        fields = {
            "fixture_id": "id", "kickoff_utc": "utcDate",
            "competition": "competition.name", "home_team": "homeTeam.name",
            "away_team": "awayTeam.name", "home_goals": "score.fullTime.home",
            "away_goals": "score.fullTime.away",
        }
    path.write_text(json.dumps({"records_path": "data.matches", "fields": fields}), encoding="utf-8")
    return path


def sample_match(*, with_score=False):
    match = {
        "id": "fixture-100",
        "utcDate": "2026-12-16T15:00:00Z",
        "competition": {"name": "Premier Division"},
        "homeTeam": {"name": "Home Club"},
        "awayTeam": {"name": "Away Club"},
        "status": "SCHEDULED",
    }
    if with_score:
        match["score"] = {"fullTime": {"home": 2, "away": 1}}
    return match


def test_normalizes_authorized_raw_fixture_capture_using_explicit_mapping(tmp_path):
    ledger_path = tmp_path / "observations.sqlite"
    ledger = ObservationLedger(ledger_path)
    observation_id = append_observation(
        ledger, "fixture-batch-1", {"data": {"matches": [sample_match()]}}
    )
    mapping = mapping_file(tmp_path, "fixtures")
    output = tmp_path / "normalized" / "fixtures.csv"

    result = normalize_captured_observations(
        ledger_path=ledger_path, observation_ids=[observation_id],
        kind="fixtures", mapping_json=mapping, output_csv=output,
    )

    assert result["records_written"] == 1
    with output.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert rows[0]["fixture_id"] == "fixture-100"
    assert rows[0]["source"] == "licensed-feed"
    assert rows[0]["retrieved_at_utc"] == "2026-12-16T07:00:00Z"
    assert rows[0]["status"] == "scheduled"


def test_normalizes_historical_results_into_canonical_ingestion_schema(tmp_path):
    ledger_path = tmp_path / "observations.sqlite"
    ledger = ObservationLedger(ledger_path)
    observation_id = append_observation(
        ledger, "history-batch-1", {"data": {"matches": [sample_match(with_score=True)]}}
    )
    mapping = mapping_file(tmp_path, "history")
    output = tmp_path / "history.csv"

    result = normalize_captured_observations(
        ledger_path=ledger_path, observation_ids=[observation_id],
        kind="history", mapping_json=mapping, output_csv=output,
    )

    assert result["records_written"] == 1
    with output.open(encoding="utf-8", newline="") as handle:
        row = next(csv.DictReader(handle))
    assert row["match_id"] == "fixture-100"
    assert row["home_goals"] == "2"
    assert row["away_goals"] == "1"
    assert row["source"] == "licensed-feed"


def test_normalizer_rejects_observations_without_authorization_provenance(tmp_path):
    ledger_path = tmp_path / "observations.sqlite"
    ledger = ObservationLedger(ledger_path)
    observation_id = append_observation(
        ledger, "unapproved-batch", {"data": {"matches": [sample_match()]}}, authorized=False
    )
    with pytest.raises(ValueError, match="lacks authorization provenance"):
        normalize_captured_observations(
            ledger_path=ledger_path, observation_ids=[observation_id],
            kind="fixtures", mapping_json=mapping_file(tmp_path, "fixtures"),
            output_csv=tmp_path / "fixtures.csv",
        )


def test_normalizer_rejects_duplicate_fixture_ids_across_observations(tmp_path):
    ledger_path = tmp_path / "observations.sqlite"
    ledger = ObservationLedger(ledger_path)
    first = append_observation(ledger, "batch-1", {"data": {"matches": [sample_match()]}})
    second = append_observation(
        ledger, "batch-2", {"data": {"matches": [sample_match()]}},
        observed_at=datetime(2026, 12, 16, 7, 5, tzinfo=UTC),
    )
    with pytest.raises(ValueError, match="duplicate fixture ID"):
        normalize_captured_observations(
            ledger_path=ledger_path, observation_ids=[first, second],
            kind="fixtures", mapping_json=mapping_file(tmp_path, "fixtures"),
            output_csv=tmp_path / "fixtures.csv",
        )


def test_normalizer_rejects_missing_provider_mapping_fields(tmp_path):
    ledger_path = tmp_path / "observations.sqlite"
    ledger = ObservationLedger(ledger_path)
    observation_id = append_observation(
        ledger, "batch-1", {"data": {"matches": [sample_match()]}}
    )
    mapping = tmp_path / "bad-mapping.json"
    mapping.write_text(json.dumps({"records_path": "data.matches", "fields": {"fixture_id": "id"}}))
    with pytest.raises(ValueError, match="provider field mapping missing"):
        normalize_captured_observations(
            ledger_path=ledger_path, observation_ids=[observation_id],
            kind="fixtures", mapping_json=mapping, output_csv=tmp_path / "fixtures.csv",
        )

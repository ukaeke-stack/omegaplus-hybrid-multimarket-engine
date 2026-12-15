from datetime import datetime, timezone

import pytest

from omegaplus_engine.data.adapters_openfootball import convert_rows
from omegaplus_engine.data.schema_v2 import read_v2_snapshot, write_v2_snapshot

COMMIT = "c" * 40
RETRIEVED = datetime(2026, 12, 15, 8, 0, tzinfo=timezone.utc)
MAPPING = {
    "Nigeria Professional League": {
        "competition_id": "nga1",
        "country": "Nigeria",
        "season": "2024-25",
    }
}
ROW = {
    "match_id": "a" * 64,
    "competition": "Nigeria Professional League",
    "kickoff_local": "2025-01-12T16:30",
    "kickoff_time_precision": "minute",
    "timezone_status": "unknown_source_local_timezone",
    "home_team": "Home FC",
    "away_team": "Away FC",
    "home_goals": 2,
    "away_goals": 1,
    "source_id": "openfootball_world",
    "source_path": "world/africa/nigeria/2024-25_ng1.txt",
    "source_line": 18,
}


def test_openfootball_conversion_is_date_only_and_keeps_source_line_url(tmp_path):
    records = convert_rows(
        [ROW], competition_metadata=MAPPING, commit=COMMIT,
        retrieved_at_utc=RETRIEVED, upstream_licence="CC-BY-4.0",
    )
    record = records[0]
    assert record.match_date.isoformat() == "2025-01-12"
    assert record.kickoff_utc is None
    assert record.date_precision == "date"
    assert record.upstream_source_url.endswith(
        f"/blob/{COMMIT}/world/africa/nigeria/2024-25_ng1.txt#L18"
    )
    assert record.upstream_licence == "CC-BY-4.0"
    path = tmp_path / "canonical.csv"
    write_v2_snapshot(records, path)
    assert read_v2_snapshot(path) == records


def test_openfootball_conversion_refuses_unknown_competition_metadata():
    with pytest.raises(ValueError, match="no reviewed metadata"):
        convert_rows(
            [ROW], competition_metadata={}, commit=COMMIT,
            retrieved_at_utc=RETRIEVED, upstream_licence="review-pending",
        )


def test_openfootball_conversion_requires_explicit_licence_label():
    with pytest.raises(ValueError, match="explicitly supplied"):
        convert_rows(
            [ROW], competition_metadata=MAPPING, commit=COMMIT,
            retrieved_at_utc=RETRIEVED, upstream_licence="",
        )


def test_openfootball_conversion_rejects_unknown_timezone_claim_changes():
    row = {**ROW, "timezone_status": "UTC"}
    with pytest.raises(ValueError, match="unexpected timezone status"):
        convert_rows(
            [row], competition_metadata=MAPPING, commit=COMMIT,
            retrieved_at_utc=RETRIEVED, upstream_licence="review-pending",
        )


def test_openfootball_conversion_requires_explicit_retrieval_timezone():
    with pytest.raises(ValueError, match="timezone-aware"):
        convert_rows(
            [ROW], competition_metadata=MAPPING, commit=COMMIT,
            retrieved_at_utc=datetime(2026, 12, 15, 8, 0),
            upstream_licence="review-pending",
        )


def test_openfootball_conversion_rejects_duplicate_source_row_identity():
    with pytest.raises(ValueError, match="duplicate source match identity"):
        convert_rows(
            [ROW, ROW], competition_metadata=MAPPING, commit=COMMIT,
            retrieved_at_utc=RETRIEVED, upstream_licence="review-pending",
        )

from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.data.binary_market_target_dataset import (
    build_binary_market_target_dataset,
)
from omegaplus_engine.data.schema_v2 import CanonicalMatchV2


BASE = datetime(2026, 1, 1, tzinfo=timezone.utc)


def record(match_id, home, away, *, precision="timestamp", kickoff=BASE,
           retrieved=BASE + timedelta(hours=3)):
    return CanonicalMatchV2(
        match_id=match_id,
        competition_id="league-1",
        competition_name="Test League",
        country="Testland",
        season="2025-26",
        round="1",
        match_date=kickoff.date(),
        kickoff_utc=kickoff if precision == "timestamp" else None,
        date_precision=precision,
        home_team="Home FC",
        away_team="Away FC",
        home_goals=home,
        away_goals=away,
        source="canonical-test",
        retrieved_at_utc=retrieved,
        upstream_source="official-feed",
        upstream_source_url="https://example.test/results",
        upstream_licence="test-licence",
    )


def build(records, markets):
    return build_binary_market_target_dataset(
        records,
        market_ids=markets,
        independently_settled_match_ids=[
            item.match_id for item in records if item.date_precision == "timestamp"
        ],
    )


def test_builds_market_isolated_rows_and_preserves_provenance():
    dataset = build(
        [record("m1", 2, 1), record("m2", 0, 0)],
        ["over_2_5", "both_teams_to_score"],
    )
    assert dataset.input_match_count == 2
    assert dataset.timestamped_match_count == 2
    assert dataset.date_only_excluded_count == 0
    assert len(dataset.rows) == 4
    by_key = {(row.match_id, row.market_id): row for row in dataset.rows}
    assert by_key[("m1", "over_2_5")].outcome is True
    assert by_key[("m1", "both_teams_to_score")].outcome is True
    assert by_key[("m2", "over_2_5")].outcome is False
    assert by_key[("m1", "over_2_5")].upstream_licence == "test-licence"
    assert by_key[("m1", "over_2_5")].retrieved_at_utc == BASE + timedelta(hours=3)


def test_excludes_date_only_rows_from_chronological_dataset():
    dataset = build(
        [record("m1", 2, 1), record("m2", 0, 0, precision="date")],
        ["over_2_5"],
    )
    assert dataset.timestamped_match_count == 1
    assert dataset.date_only_excluded_count == 1
    assert [row.match_id for row in dataset.rows] == ["m1"]


def test_rejects_timestamped_result_without_independent_settlement_evidence():
    with pytest.raises(ValueError, match="lacks independent settlement evidence"):
        build_binary_market_target_dataset(
            [record("m1", 2, 1)],
            market_ids=["over_2_5"],
            independently_settled_match_ids=[],
        )


def test_rejects_unknown_or_duplicate_settlement_evidence():
    with pytest.raises(ValueError, match="unknown match IDs"):
        build_binary_market_target_dataset(
            [record("m1", 2, 1)],
            market_ids=["over_2_5"],
            independently_settled_match_ids=["not-in-dataset"],
        )
    with pytest.raises(ValueError, match="must be unique"):
        build_binary_market_target_dataset(
            [record("m1", 2, 1)],
            market_ids=["over_2_5"],
            independently_settled_match_ids=["m1", "m1"],
        )


def test_rejects_result_retrieved_before_kickoff():
    with pytest.raises(ValueError, match="retrieved before kickoff"):
        build(
            [record("m1", 2, 1, retrieved=BASE - timedelta(minutes=1))],
            ["over_2_5"],
        )


def test_rejects_unsupported_market_and_invalid_market_list():
    with pytest.raises(ValueError, match="requires event data"):
        build([record("m1", 2, 1)], ["total_corners_9_5"])
    with pytest.raises(ValueError, match="unique"):
        build([record("m1", 2, 1)], ["over_2_5", "over_2_5"])
    with pytest.raises(ValueError, match="non-empty"):
        build([record("m1", 2, 1)], [""])



def test_v3_market_target_row_retains_explicit_sport_scope():
    from omegaplus_engine.data.schema_v3 import CanonicalMatchV3

    row = CanonicalMatchV3(
        sport_id="football",
        match_id="v3-match",
        competition_id="league-1",
        competition_name="Test League",
        country="Testland",
        season="2025-26",
        round="1",
        match_date=BASE.date(),
        kickoff_utc=BASE,
        date_precision="timestamp",
        home_team="Home FC",
        away_team="Away FC",
        home_goals=2,
        away_goals=1,
        source="canonical-test",
        retrieved_at_utc=BASE + timedelta(hours=3),
        upstream_source="official-feed",
        upstream_source_url="https://example.test/results",
        upstream_licence="test-licence",
    )
    dataset = build_binary_market_target_dataset(
        [row],
        market_ids=["over_2_5"],
        independently_settled_match_ids=[("football", "v3-match")],
    )
    assert dataset.rows[0].sport_id == "football"
    assert dataset.rows[0].match_id == "v3-match"

    with pytest.raises(ValueError, match="require composite settlement identity"):
        build_binary_market_target_dataset(
            [row],
            market_ids=["over_2_5"],
            independently_settled_match_ids=["v3-match"],
        )


def test_binary_market_target_dataset_rejects_nonfootball_v3_records():
    from omegaplus_engine.data.schema_v3 import CanonicalMatchV3

    row = CanonicalMatchV3(
        sport_id="basketball",
        match_id="basketball-match",
        competition_id="league-1",
        competition_name="Test League",
        country="Testland",
        season="2025-26",
        round="1",
        match_date=BASE.date(),
        kickoff_utc=BASE,
        date_precision="timestamp",
        home_team="Home BC",
        away_team="Away BC",
        home_goals=80,
        away_goals=76,
        source="canonical-test",
        retrieved_at_utc=BASE + timedelta(hours=3),
        upstream_source="official-feed",
        upstream_source_url="https://example.test/results",
        upstream_licence="test-licence",
    )
    with pytest.raises(ValueError, match="football-only"):
        build_binary_market_target_dataset(
            [row],
            market_ids=["over_2_5"],
            independently_settled_match_ids=["basketball-match"],
        )



def test_target_builder_rejects_legacy_v2_and_scoped_v3_id_collision():
    from omegaplus_engine.data.schema_v3 import CanonicalMatchV3

    legacy = record("shared-id", 2, 1)
    scoped = CanonicalMatchV3(
        sport_id="football", match_id="shared-id", competition_id="league-1",
        competition_name="Test League", country="Testland", season="2025-26",
        round="1", match_date=BASE.date(), kickoff_utc=BASE,
        date_precision="timestamp", home_team="Home FC", away_team="Away FC",
        home_goals=2, away_goals=1, source="canonical-test",
        retrieved_at_utc=BASE + timedelta(hours=3),
        upstream_source="official-feed", upstream_source_url="https://example.test/results",
        upstream_licence="test-licence",
    )
    with pytest.raises(ValueError, match="scoped and unscoped"):
        build_binary_market_target_dataset(
            [legacy, scoped],
            market_ids=["over_2_5"],
            independently_settled_match_ids=["shared-id", ("football", "shared-id")],
        )

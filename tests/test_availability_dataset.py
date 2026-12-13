from datetime import date, datetime, timedelta, timezone

from omegaplus_engine.data.availability_dataset import (
    build_availability_aware_v2_feature_dataset,
)
from omegaplus_engine.data.result_versions import ResultVersion
from omegaplus_engine.data.schema_v2 import CanonicalMatchV2

UTC = timezone.utc
TRAINING_CUTOFF = datetime(2025, 9, 1, tzinfo=UTC)


def fixture(mid, day, home, away, *, source="provider-a", precision="timestamp"):
    kickoff = datetime(2025, 8, day, 15, tzinfo=UTC) if precision == "timestamp" else None
    return CanonicalMatchV2(
        match_id=mid,
        competition_id="league-1",
        competition_name="Example League",
        country="Example",
        season="2025",
        round=None,
        match_date=date(2025, 8, day),
        kickoff_utc=kickoff,
        date_precision=precision,
        home_team=home,
        away_team=away,
        home_goals=99,
        away_goals=99,
        source=source,
        retrieved_at_utc=TRAINING_CUTOFF,
        upstream_source="provider",
        upstream_source_url="https://example.test/match",
        upstream_licence="CC0",
    )


def result(mid, day, hg, ag, *, status="final", source="provider-a", supersedes=None):
    return ResultVersion(
        match_id=mid,
        source=source,
        source_result_id=f"source-{mid}",
        status=status,
        home_goals=hg if status != "void" else None,
        away_goals=ag if status != "void" else None,
        recorded_at_utc=datetime(2025, 8, day, 20, tzinfo=UTC),
        source_updated_at_utc=datetime(2025, 12, 1, tzinfo=UTC),
        source_url="https://example.test/result",
        licence="CC0",
        supersedes_version_id=supersedes,
    )


def test_features_use_only_results_observed_by_target_kickoff_and_labels_use_training_cutoff():
    old = fixture("old", 1, "Home FC", "Other")
    target = fixture("target", 10, "Home FC", "Away FC")
    versions = [
        result("old", 1, 2, 0),  # recorded 20:00 on Aug 1
        result("target", 10, 1, 2),
    ]
    dataset = build_availability_aware_v2_feature_dataset(
        [old, target], versions, training_as_of_utc=TRAINING_CUTOFF
    )
    example = next(row for row in dataset.examples if row.match_id == "target")
    assert example.features["home_team"]["overall"]["matches"] == 1
    assert example.features["home_team"]["overall"]["goals_for_per_match"] == 2
    assert example.target_over_2_5 is True
    # Canonical row deliberately contains 99-99: labels must come from ledger.
    assert (example.home_goals, example.away_goals) == (1, 2)


def test_late_recorded_historical_result_is_not_used_in_earlier_features():
    old = fixture("old", 1, "Home FC", "Other")
    target = fixture("target", 10, "Home FC", "Away FC")
    old_result = ResultVersion(
        match_id="old", source="provider-a", source_result_id="source-old",
        status="final", home_goals=5, away_goals=0,
        recorded_at_utc=datetime(2025, 8, 10, 21, tzinfo=UTC),
        source_updated_at_utc=datetime(2025, 12, 1, tzinfo=UTC),
    )
    versions = [old_result, result("target", 10, 1, 2)]
    dataset = build_availability_aware_v2_feature_dataset(
        [old, target], versions, training_as_of_utc=TRAINING_CUTOFF
    )
    example = next(row for row in dataset.examples if row.match_id == "target")
    assert example.features["home_team"]["overall"]["matches"] == 0
    assert dataset.historical_results_unavailable_at_kickoff == 1


def test_corrected_score_does_not_rewrite_feature_history_before_correction_was_seen():
    old = fixture("old", 1, "Home FC", "Other")
    target = fixture("target", 10, "Home FC", "Away FC")
    first = result("old", 1, 1, 0)
    correction = ResultVersion(
        match_id="old", source="provider-a", source_result_id="source-old",
        status="final", home_goals=4, away_goals=0,
        recorded_at_utc=datetime(2025, 8, 10, 22, tzinfo=UTC),
        source_updated_at_utc=datetime(2025, 12, 1, tzinfo=UTC),
        supersedes_version_id=first.version_id,
    )
    dataset = build_availability_aware_v2_feature_dataset(
        [old, target], [first, correction, result("target", 10, 1, 2)],
        training_as_of_utc=TRAINING_CUTOFF,
    )
    example = next(row for row in dataset.examples if row.match_id == "target")
    assert example.features["home_team"]["overall"]["goals_for_per_match"] == 1


def test_date_only_fixtures_are_excluded_and_void_labels_are_not_trained():
    valid = fixture("valid", 10, "A FC", "B FC")
    date_only = fixture("date-only", 11, "C FC", "D FC", precision="date")
    void = fixture("void", 12, "E FC", "F FC")
    versions = [
        result("valid", 10, 1, 2),
        result("void", 12, 0, 0, status="void"),
    ]
    dataset = build_availability_aware_v2_feature_dataset(
        [valid, date_only, void], versions, training_as_of_utc=TRAINING_CUTOFF
    )
    assert [row.match_id for row in dataset.examples] == ["valid"]
    assert dataset.date_only_excluded == 1
    assert dataset.void_at_training_cutoff == 1
    assert dataset.missing_final_result_at_training_cutoff == 0


def test_missing_or_provisional_target_result_is_not_a_training_label():
    target = fixture("target", 10, "Home FC", "Away FC")
    provisional = result("target", 10, 1, 2, status="provisional")
    dataset = build_availability_aware_v2_feature_dataset(
        [target], [provisional], training_as_of_utc=TRAINING_CUTOFF
    )
    assert dataset.examples == ()
    assert dataset.missing_final_result_at_training_cutoff == 1

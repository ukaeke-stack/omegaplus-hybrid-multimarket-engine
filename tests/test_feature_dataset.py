from datetime import date, datetime, timedelta, timezone

import pytest

from omegaplus_engine.data.availability import ResultAvailability
from omegaplus_engine.data.feature_dataset import build_v2_feature_dataset
from omegaplus_engine.data.schema_v2 import CanonicalMatchV2, CanonicalResultVersion
from omegaplus_engine.data.team_mapping import TeamMapping


def match(mid, day, home, away, hg, ag, *, precision="timestamp"):
    kickoff = datetime(2025, 8, day, 15, tzinfo=timezone.utc) if precision == "timestamp" else None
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
        home_goals=hg,
        away_goals=ag,
        source="provider-a",
        retrieved_at_utc=datetime(2026, 1, 1, tzinfo=timezone.utc),
        upstream_source="provider",
        upstream_source_url="https://example.org/match",
        upstream_licence="CC0",
    )


def test_builder_excludes_date_only_and_uses_only_earlier_kickoffs():
    rows = [
        match("m1", 1, "Old Name FC", "Other", 2, 0),
        match("m2", 10, "Home FC", "Away FC", 1, 2),
        match("m3", 10, "Home FC", "Other", 8, 0),
        match("m4", 11, "Away FC", "Other", 0, 1),
        match("date-only", 12, "Some", "Team", 1, 0, precision="date"),
    ]
    aliases = TeamMapping()
    aliases.add("Old Name FC", "Home FC", provider="provider-a", competition="league-1")
    dataset = build_v2_feature_dataset(rows, team_mapping=aliases)

    assert dataset.input_rows == 5
    assert dataset.timestamped_rows == 4
    assert dataset.date_only_excluded == 1
    assert [item.match_id for item in dataset.examples] == ["m1", "m2", "m3", "m4"]

    target = next(item for item in dataset.examples if item.match_id == "m2")
    assert target.home_team == "Home FC"
    assert target.features["home_team"]["overall"]["matches"] == 1
    assert target.features["home_team"]["overall"]["goals_for_per_match"] == 2


def test_same_kickoff_fixtures_do_not_leak_into_each_other():
    rows = [
        match("same-a", 10, "Home FC", "Away FC", 7, 1),
        match("same-b", 10, "Home FC", "Other", 0, 0),
    ]
    dataset = build_v2_feature_dataset(rows)
    for example in dataset.examples:
        assert example.features["home_team"]["overall"]["matches"] == 0


def test_builder_rejects_duplicate_ids():
    row = match("duplicate", 1, "A", "B", 1, 0)
    with pytest.raises(ValueError, match="duplicate"):
        build_v2_feature_dataset([row, row])


def test_builder_rejects_invalid_window():
    with pytest.raises(ValueError, match="positive"):
        build_v2_feature_dataset([match("m1", 1, "A", "B", 1, 0)], window=0)



def availability(mid, available, retrieved=None, version="v1"):
    return ResultAvailability(
        match_id=mid,
        version_id=version,
        result_available_at_utc=datetime(2025, 8, available, 17, tzinfo=timezone.utc),
        retrieved_at_utc=datetime(2026, 1, 1, tzinfo=timezone.utc) if retrieved is None else retrieved,
        availability_method="archived_observation",
        evidence_ref=f"https://example.org/archive/{mid}/{version}",
        provider="provider-a",
    )


def test_availability_ledger_excludes_results_not_public_by_forecast_cutoff():
    rows = [
        match("visible", 1, "Home FC", "Other", 2, 0),
        match("late", 9, "Home FC", "Other", 8, 0),
        match("target", 10, "Home FC", "Away FC", 1, 2),
    ]
    ledger = [
        availability("visible", 1),
        availability("late", 10),
    ]
    dataset = build_v2_feature_dataset(
        rows, availability_ledger=ledger,
        result_versions=[
            CanonicalResultVersion("visible", "v1", 2, 0),
            CanonicalResultVersion("late", "v1", 8, 0),
        ],
        require_result_availability=True
    )
    target = next(item for item in dataset.examples if item.match_id == "target")
    assert target.features["home_team"]["overall"]["matches"] == 1
    assert target.features["home_team"]["overall"]["goals_for_per_match"] == 2


def test_strict_availability_mode_requires_a_ledger():
    with pytest.raises(ValueError, match="requires availability_ledger"):
        build_v2_feature_dataset(
            [match("m1", 1, "A", "B", 1, 0)],
            require_result_availability=True,
        )



def test_strict_feature_builder_requires_snapshot_even_for_single_version():
    rows = [
        match("history", 1, "Home FC", "Other", 2, 0),
        match("target", 10, "Home FC", "Away FC", 1, 2),
    ]
    with pytest.raises(ValueError, match="requires an exact score snapshot"):
        build_v2_feature_dataset(
            rows,
            availability_ledger=[availability("history", 1, version="v1")],
            require_result_availability=True,
        )

def test_feature_builder_fails_closed_on_multiple_unbound_result_versions():
    rows = [
        match("history", 1, "Home FC", "Other", 2, 0),
        match("target", 10, "Home FC", "Away FC", 1, 2),
    ]
    ledger = [
        availability("history", 1, version="v1"),
        availability("history", 2, version="v2"),
    ]
    with pytest.raises(ValueError, match="missing score snapshot"):
        build_v2_feature_dataset(rows, availability_ledger=ledger)



def test_corrected_score_uses_only_the_version_visible_at_each_cutoff():
    rows = [
        match("history", 1, "Home FC", "Other", 4, 0),
        match("forecast-before-correction", 10, "Home FC", "Away FC", 0, 0),
        match("forecast-after-correction", 11, "Home FC", "Away FC", 0, 0),
    ]
    ledger = [
        availability("history", 1, version="v1"),
        availability("history", 10, version="v2"),
        availability("forecast-before-correction", 10, version="v1"),
    ]
    versions = [
        CanonicalResultVersion("history", "v1", 1, 0),
        CanonicalResultVersion("history", "v2", 4, 0),
        CanonicalResultVersion("forecast-before-correction", "v1", 0, 0),
    ]
    dataset = build_v2_feature_dataset(
        rows, availability_ledger=ledger, result_versions=versions,
        require_result_availability=True,
    )
    before = next(
        item for item in dataset.examples
        if item.match_id == "forecast-before-correction"
    )
    after = next(
        item for item in dataset.examples
        if item.match_id == "forecast-after-correction"
    )
    assert before.features["home_team"]["overall"]["goals_for_per_match"] == 1
    assert after.features["home_team"]["overall"]["goals_for_per_match"] == 2.0


def test_corrected_result_requires_a_matching_score_snapshot():
    rows = [
        match("history", 1, "Home FC", "Other", 4, 0),
        match("forecast", 11, "Home FC", "Away FC", 0, 0),
    ]
    ledger = [
        availability("history", 1, version="v1"),
        availability("history", 10, version="v2"),
    ]
    with pytest.raises(ValueError, match="missing score snapshot"):
        build_v2_feature_dataset(rows, availability_ledger=ledger)

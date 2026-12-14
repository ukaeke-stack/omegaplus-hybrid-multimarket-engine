from datetime import date, datetime, timedelta, timezone

import pytest

from omegaplus_engine.data.feature_dataset import build_v2_feature_dataset
from omegaplus_engine.data.schema_v2 import CanonicalMatchV2
from omegaplus_engine.data.team_mapping import TeamMapping


def match(mid, day, home, away, hg, ag, *, precision="timestamp", licence="CC0", retrieved=None):
    kickoff = datetime(2025, 8, day, 15, tzinfo=timezone.utc) if precision == "timestamp" else None
    retrieved_at = retrieved or (kickoff + timedelta(hours=2) if kickoff else datetime(2026, 1, 1, tzinfo=timezone.utc))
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
        retrieved_at_utc=retrieved_at,
        upstream_source="provider",
        upstream_source_url="https://example.org/match",
        upstream_licence=licence,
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
    dataset = build_v2_feature_dataset(rows, team_mapping=aliases, approved_training_licences=["cc0"])

    assert dataset.input_rows == 5
    assert dataset.timestamped_rows == 4
    assert dataset.date_only_excluded == 1
    assert dataset.training_eligible_rows == 4
    assert dataset.licence_excluded == 0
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
    dataset = build_v2_feature_dataset(rows, approved_training_licences=["CC0"])
    for example in dataset.examples:
        assert example.features["home_team"]["overall"]["matches"] == 0


def test_builder_rejects_duplicate_ids():
    row = match("duplicate", 1, "A", "B", 1, 0)
    with pytest.raises(ValueError, match="duplicate"):
        build_v2_feature_dataset([row, row])


def test_builder_rejects_invalid_window():
    with pytest.raises(ValueError, match="positive"):
        build_v2_feature_dataset([match("m1", 1, "A", "B", 1, 0)], window=0)


def test_empty_licence_allowlist_fails_closed():
    rows = [match("m1", 1, "A", "B", 2, 1)]
    dataset = build_v2_feature_dataset(rows)
    assert dataset.examples == ()
    assert dataset.training_eligible_rows == 0
    assert dataset.licence_excluded == 1


def test_unapproved_rows_are_excluded_from_targets_and_feature_history():
    rows = [
        match("approved-old", 1, "Home FC", "Other", 2, 0, licence="CC0"),
        match("unapproved-middle", 5, "Home FC", "Other", 9, 0, licence="Unknown terms"),
        match("approved-target", 10, "Home FC", "Away FC", 1, 0, licence="CC0"),
    ]
    dataset = build_v2_feature_dataset(rows, approved_training_licences=["cc0"])

    assert [item.match_id for item in dataset.examples] == ["approved-old", "approved-target"]
    assert dataset.timestamped_rows == 3
    assert dataset.training_eligible_rows == 2
    assert dataset.licence_excluded == 1
    target = next(item for item in dataset.examples if item.match_id == "approved-target")
    assert target.features["home_team"]["overall"]["matches"] == 1
    assert target.features["home_team"]["overall"]["goals_for_per_match"] == 2


def test_invalid_licence_allowlist_entry_is_rejected():
    with pytest.raises(ValueError, match="non-empty strings"):
        build_v2_feature_dataset(
            [match("m1", 1, "A", "B", 1, 0)],
            approved_training_licences=["  "],
        )



def test_history_excludes_results_retrieved_after_target_kickoff():
    target_kickoff = datetime(2025, 8, 10, 15, tzinfo=timezone.utc)
    rows = [
        match("available-old", 1, "Home FC", "Other", 2, 0),
        match(
            "late-result", 5, "Home FC", "Other", 9, 0,
            retrieved=datetime(2025, 8, 11, 12, tzinfo=timezone.utc),
        ),
        match("target", 10, "Home FC", "Away FC", 1, 0),
    ]
    dataset = build_v2_feature_dataset(rows, approved_training_licences=["CC0"])
    target = next(item for item in dataset.examples if item.match_id == "target")

    assert target.kickoff_utc == target_kickoff
    assert target.features["home_team"]["overall"]["matches"] == 1
    assert target.features["home_team"]["overall"]["goals_for_per_match"] == 2


def test_history_excludes_result_retrieved_exactly_at_target_kickoff():
    rows = [
        match("same-time-result", 1, "Home FC", "Other", 9, 0,
              retrieved=datetime(2025, 8, 10, 15, tzinfo=timezone.utc)),
        match("target", 10, "Home FC", "Away FC", 1, 0),
    ]
    dataset = build_v2_feature_dataset(rows, approved_training_licences=["CC0"])
    target = next(item for item in dataset.examples if item.match_id == "target")
    assert target.features["home_team"]["overall"]["matches"] == 0

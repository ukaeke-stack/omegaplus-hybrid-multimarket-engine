from datetime import date, datetime, timedelta, timezone

import pytest

from omegaplus_engine.data.availability_evidence import AvailabilityEvidence
from omegaplus_engine.data.feature_dataset import build_v2_feature_dataset, snapshot_feature_dataset
from omegaplus_engine.data.schema_v2 import CanonicalMatchV2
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


def test_feature_dataset_snapshot_excludes_outcome_labels_and_scores():
    rows = [
        match("m1", 1, "A", "B", 2, 0),
        match("m2", 10, "A", "C", 1, 2),
    ]
    dataset = build_v2_feature_dataset(rows)
    snapshot = snapshot_feature_dataset(
        dataset,
        dataset_id="canonical-v2-test",
        feature_generation_version="team-form-v1",
        source_dataset_sha256="a" * 64,
    )
    payload = snapshot.as_dict()
    assert payload["example_count"] == 2
    for example in payload["examples"]:
        assert "features" in example
        assert "target_over_2_5" not in example
        assert "home_goals" not in example
        assert "away_goals" not in example



def evidence(match_id, capture_day, capture_hour, *, home="Home FC", away="Away FC", score="2-0"):
    return AvailabilityEvidence(
        evidence_id=f"evidence-{match_id}",
        match_id=match_id,
        subject="result",
        source_name="Official archived match page",
        source_url=f"https://example.org/matches/{match_id}",
        evidence_class="ARCHIVE_CAPTURE_UPPER_BOUND",
        retrieved_at_utc=datetime(2026, 1, 1, tzinfo=timezone.utc),
        archive_capture_at_utc=datetime(2025, 8, capture_day, capture_hour, tzinfo=timezone.utc),
        content_sha256="a" * 64,
        parser_version="test-1",
        review_status="verified",
        reviewed_at_utc=datetime(2026, 1, 2, tzinfo=timezone.utc),
        reviewer_id="human-reviewer",
        observed_home_team=home,
        observed_away_team=away,
        observed_score=score,
    )


def test_point_in_time_builder_excludes_history_not_observed_by_target_kickoff():
    rows = [
        match("m1", 1, "Home FC", "Away FC", 2, 0),
        match("m2", 2, "Home FC", "Away FC", 1, 2),
        match("m3", 3, "Away FC", "Other", 0, 1),
    ]
    evidence_by_id = {
        "m1": evidence("m1", 2, 16),  # after m2 kickoff, before m3 kickoff
        "m2": evidence("m2", 2, 18, score="1-2"),  # before m3 kickoff
        "m3": evidence("m3", 3, 18, home="Away FC", away="Other", score="0-1"),
    }
    dataset = build_v2_feature_dataset(
        rows,
        availability_evidence=evidence_by_id,
        training_cutoff_utc=datetime(2025, 8, 5, tzinfo=timezone.utc),
    )
    m2 = next(item for item in dataset.examples if item.match_id == "m2")
    m3 = next(item for item in dataset.examples if item.match_id == "m3")
    assert m2.features["home_team"]["overall"]["matches"] == 0
    assert m3.features["home_team"]["overall"]["matches"] == 2
    assert dataset.availability_excluded_targets == 0
    assert dataset.availability_excluded_history_observations == 1


def test_point_in_time_builder_excludes_targets_without_label_evidence_by_training_cutoff():
    rows = [
        match("m1", 1, "A", "B", 1, 0),
        match("m2", 2, "A", "C", 2, 1),
    ]
    evidence_by_id = {
        "m1": evidence("m1", 1, 18, home="A", away="B", score="1-0"),
        "m2": evidence("m2", 6, 18, home="A", away="C", score="2-1"),
    }
    dataset = build_v2_feature_dataset(
        rows,
        availability_evidence=evidence_by_id,
        training_cutoff_utc=datetime(2025, 8, 5, tzinfo=timezone.utc),
    )
    assert [item.match_id for item in dataset.examples] == ["m1"]
    assert dataset.availability_excluded_targets == 1


def test_point_in_time_builder_requires_evidence_and_cutoff_together():
    with pytest.raises(ValueError, match="must be supplied together"):
        build_v2_feature_dataset(
            [match("m1", 1, "A", "B", 1, 0)],
            availability_evidence={},
        )


def test_point_in_time_builder_requires_timezone_aware_training_cutoff():
    with pytest.raises(ValueError, match="timezone-aware"):
        build_v2_feature_dataset(
            [match("m1", 1, "A", "B", 1, 0)],
            availability_evidence={},
            training_cutoff_utc=datetime(2025, 8, 5),
        )


def test_point_in_time_builder_rejects_result_evidence_predating_its_match_kickoff():
    rows = [
        match("m1", 1, "A", "B", 1, 0),
        match("m2", 2, "A", "C", 2, 1),
    ]
    evidence_by_id = {
        "m1": evidence("m1", 1, 14, home="A", away="B", score="1-0"),  # before kickoff
        "m2": evidence("m2", 2, 18, home="A", away="C", score="2-1"),
    }
    dataset = build_v2_feature_dataset(
        rows,
        availability_evidence=evidence_by_id,
        training_cutoff_utc=datetime(2025, 8, 5, tzinfo=timezone.utc),
    )
    assert [item.match_id for item in dataset.examples] == ["m2"]
    assert dataset.availability_excluded_targets == 1
    m2 = dataset.examples[0]
    assert m2.features["home_team"]["overall"]["matches"] == 0
    assert dataset.availability_excluded_history_observations == 1


def test_point_in_time_builder_rejects_untyped_evidence_values():
    with pytest.raises(ValueError, match="AvailabilityEvidence"):
        build_v2_feature_dataset(
            [match("m1", 1, "A", "B", 1, 0)],
            availability_evidence={"m1": object()},
            training_cutoff_utc=datetime(2025, 8, 5, tzinfo=timezone.utc),
        )


def test_point_in_time_builder_rejects_non_datetime_training_cutoff():
    with pytest.raises(ValueError, match="timezone-aware datetime"):
        build_v2_feature_dataset(
            [match("m1", 1, "A", "B", 1, 0)],
            availability_evidence={},
            training_cutoff_utc="2025-08-05T00:00:00Z",
        )



def test_point_in_time_builder_rejects_non_mapping_evidence_container():
    with pytest.raises(ValueError, match="must be a mapping"):
        build_v2_feature_dataset(
            [match("m1", 1, "A", "B", 1, 0)],
            availability_evidence=[],
            training_cutoff_utc=datetime(2025, 8, 5, tzinfo=timezone.utc),
        )


def test_point_in_time_builder_rejects_evidence_for_wrong_fixture_or_score():
    rows = [
        match("m1", 1, "Home FC", "Away FC", 2, 0),
        match("m2", 2, "Home FC", "Other", 1, 2),
    ]
    evidence_by_id = {
        "m1": evidence("m1", 1, 18, home="Wrong FC", away="Away FC", score="2-0"),
        "m2": evidence("m2", 2, 18, home="Home FC", away="Other", score="9-0"),
    }
    dataset = build_v2_feature_dataset(
        rows,
        availability_evidence=evidence_by_id,
        training_cutoff_utc=datetime(2025, 8, 5, tzinfo=timezone.utc),
    )
    assert dataset.examples == ()
    assert dataset.availability_excluded_targets == 2



def test_point_in_time_builder_rejects_result_evidence_at_exact_kickoff():
    rows = [
        match("m1", 1, "A", "B", 1, 0),
        match("m2", 2, "A", "C", 2, 1),
    ]
    evidence_by_id = {
        # An archive capture at the scheduled kickoff cannot evidence a final result.
        "m1": AvailabilityEvidence(
            evidence_id="evidence-m1",
            match_id="m1",
            subject="result",
            source_name="Official archived match page",
            source_url="https://example.org/matches/m1",
            evidence_class="ARCHIVE_CAPTURE_UPPER_BOUND",
            retrieved_at_utc=datetime(2026, 1, 1, tzinfo=timezone.utc),
            archive_capture_at_utc=datetime(2025, 8, 1, 15, tzinfo=timezone.utc),
            content_sha256="a" * 64,
            parser_version="test-1",
            review_status="verified",
            reviewed_at_utc=datetime(2026, 1, 2, tzinfo=timezone.utc),
            reviewer_id="human-reviewer",
            observed_home_team="A",
            observed_away_team="B",
            observed_score="1-0",
        ),
        "m2": evidence("m2", 2, 18, home="A", away="C", score="2-1"),
    }
    dataset = build_v2_feature_dataset(
        rows,
        availability_evidence=evidence_by_id,
        training_cutoff_utc=datetime(2025, 8, 5, tzinfo=timezone.utc),
    )
    assert [item.match_id for item in dataset.examples] == ["m2"]
    assert dataset.availability_excluded_targets == 1
    assert dataset.availability_excluded_history_observations == 1


def test_rolling_builder_matches_reference_features_for_unordered_inputs():
    from omegaplus_engine.features.pre_match import build_team_form_features
    from omegaplus_engine.data.schema_v2 import to_feature_match_record

    rows = [
        match("m4", 4, "A", "B", 1, 2),
        match("m1", 1, "A", "C", 2, 0),
        match("m3", 3, "B", "C", 0, 1),
        match("m2", 2, "C", "A", 3, 1),
        match("m5", 4, "B", "A", 2, 2),
    ]
    dataset = build_v2_feature_dataset(rows, window=3)
    ordered = sorted(rows, key=lambda item: (item.kickoff_utc, item.match_id))

    for example in dataset.examples:
        source = next(item for item in ordered if item.match_id == example.match_id)
        history = [
            to_feature_match_record(item)
            for item in ordered
            if item.kickoff_utc < source.kickoff_utc
        ]
        expected = build_team_form_features(
            history,
            home_team=source.home_team,
            away_team=source.away_team,
            kickoff_utc=source.kickoff_utc,
            window=3,
        )
        assert example.features == expected



def test_point_in_time_history_includes_result_at_exact_target_kickoff_boundary():
    rows = [
        match("m1", 1, "A", "B", 2, 0),
        match("m2", 2, "A", "C", 1, 1),
    ]
    # The first result becomes observable exactly at m2's kickoff. The
    # availability bound is inclusive, while the historical kickoff remains
    # strictly earlier than the target kickoff.
    evidence_by_id = {
        "m1": AvailabilityEvidence(
            evidence_id="evidence-m1", match_id="m1", subject="result",
            source_name="Reviewed result archive", source_url="https://example.org/m1",
            evidence_class="ARCHIVE_CAPTURE_UPPER_BOUND",
            retrieved_at_utc=datetime(2026, 1, 1, tzinfo=timezone.utc),
            archive_capture_at_utc=datetime(2025, 8, 2, 15, tzinfo=timezone.utc),
            content_sha256="a" * 64, parser_version="test-1",
            review_status="verified", reviewed_at_utc=datetime(2026, 1, 2, tzinfo=timezone.utc),
            reviewer_id="reviewer", observed_home_team="A", observed_away_team="B",
            observed_score="2-0",
        ),
        "m2": evidence("m2", 2, 18, home="A", away="C", score="1-1"),
    }
    dataset = build_v2_feature_dataset(
        rows, availability_evidence=evidence_by_id,
        training_cutoff_utc=datetime(2025, 8, 5, tzinfo=timezone.utc),
    )
    target = next(item for item in dataset.examples if item.match_id == "m2")
    assert target.features["home_team"]["overall"]["matches"] == 1
    assert target.features["home_team"]["overall"]["goals_for_per_match"] == 2
    assert dataset.availability_excluded_history_observations == 0


def test_point_in_time_history_does_not_admit_same_kickoff_fixture():
    rows = [
        match("same-a", 2, "A", "B", 2, 0),
        match("same-b", 2, "A", "C", 1, 1),
        match("later", 3, "A", "D", 0, 1),
    ]
    evidence_by_id = {
        "same-a": evidence("same-a", 2, 18, home="A", away="B", score="2-0"),
        "same-b": evidence("same-b", 2, 18, home="A", away="C", score="1-1"),
        "later": evidence("later", 3, 18, home="A", away="D", score="0-1"),
    }
    dataset = build_v2_feature_dataset(
        rows, availability_evidence=evidence_by_id,
        training_cutoff_utc=datetime(2025, 8, 5, tzinfo=timezone.utc),
    )
    same_kickoff = [item for item in dataset.examples if item.kickoff_utc.day == 2]
    assert len(same_kickoff) == 2
    assert all(item.features["home_team"]["overall"]["matches"] == 0 for item in same_kickoff)
    later = next(item for item in dataset.examples if item.match_id == "later")
    assert later.features["home_team"]["overall"]["matches"] == 2



def test_v3_canonical_record_keeps_sport_scope_in_feature_example():
    from omegaplus_engine.data.schema_v3 import CanonicalMatchV3

    row = CanonicalMatchV3(
        sport_id="football",
        match_id="v3-match",
        competition_id="league-1",
        competition_name="Example League",
        country="Example",
        season="2025-26",
        round=None,
        match_date=date(2025, 8, 1),
        kickoff_utc=datetime(2025, 8, 1, 15, tzinfo=timezone.utc),
        date_precision="timestamp",
        home_team="Home FC",
        away_team="Away FC",
        home_goals=2,
        away_goals=1,
        source="provider-a",
        retrieved_at_utc=datetime(2025, 8, 1, 18, tzinfo=timezone.utc),
        upstream_source="provider",
        upstream_source_url="https://example.org/match",
        upstream_licence="CC0",
    )
    dataset = build_v2_feature_dataset([row])
    assert len(dataset.examples) == 1
    assert dataset.examples[0].sport_id == "football"
    assert dataset.examples[0].match_id == "v3-match"


def test_over25_feature_builder_rejects_nonfootball_v3_records():
    from omegaplus_engine.data.schema_v3 import CanonicalMatchV3

    row = CanonicalMatchV3(
        sport_id="basketball",
        match_id="basketball-match",
        competition_id="league-1",
        competition_name="Example League",
        country="Example",
        season="2025-26",
        round=None,
        match_date=date(2025, 8, 1),
        kickoff_utc=datetime(2025, 8, 1, 15, tzinfo=timezone.utc),
        date_precision="timestamp",
        home_team="Home BC",
        away_team="Away BC",
        home_goals=80,
        away_goals=76,
        source="provider-a",
        retrieved_at_utc=datetime(2025, 8, 1, 18, tzinfo=timezone.utc),
        upstream_source="provider",
        upstream_source_url="https://example.org/match",
        upstream_licence="CC0",
    )
    with pytest.raises(ValueError, match="football records only"):
        build_v2_feature_dataset([row])


def test_sport_scoped_availability_evidence_handles_reused_match_ids():
    from omegaplus_engine.data.schema_v3 import CanonicalMatchV3

    def v3(sport, home, away, hg, ag):
        return CanonicalMatchV3(
            sport_id=sport, match_id="shared-id", competition_id="league",
            competition_name="Example League", country="Example", season="2025",
            round=None, match_date=date(2025, 8, 1),
            kickoff_utc=datetime(2025, 8, 1, 15, tzinfo=timezone.utc),
            date_precision="timestamp", home_team=home, away_team=away,
            home_goals=hg, away_goals=ag, source=f"{sport}-provider",
            retrieved_at_utc=datetime(2026, 1, 1, tzinfo=timezone.utc),
            upstream_source="provider", upstream_source_url="https://example.org/match",
            upstream_licence="CC0",
        )

    football = v3("football", "Home FC", "Away FC", 2, 1)
    basketball = v3("basketball", "Home FC", "Away FC", 80, 75)

    def scoped_evidence(sport, score):
        return AvailabilityEvidence(
            evidence_id=f"ev-{sport}", sport_id=sport, match_id="shared-id",
            subject="result", source_name="Official archived match page",
            source_url=f"https://example.org/{sport}/match",
            evidence_class="ARCHIVE_CAPTURE_UPPER_BOUND",
            retrieved_at_utc=datetime(2026, 1, 1, tzinfo=timezone.utc),
            archive_capture_at_utc=datetime(2025, 8, 1, 18, tzinfo=timezone.utc),
            content_sha256="a" * 64, parser_version="test-1",
            review_status="verified",
            reviewed_at_utc=datetime(2026, 1, 2, tzinfo=timezone.utc),
            reviewer_id="reviewer", observed_home_team="Home FC",
            observed_away_team="Away FC", observed_score=score,
        )

    evidence_map = {
        ("football", "shared-id"): scoped_evidence("football", "2-1"),
        ("basketball", "shared-id"): scoped_evidence("basketball", "80-75"),
    }
    football_dataset = build_v2_feature_dataset(
        [football], availability_evidence=evidence_map,
        training_cutoff_utc=datetime(2025, 8, 2, tzinfo=timezone.utc),
    )
    assert [row.match_id for row in football_dataset.examples] == ["shared-id"]
    assert football_dataset.examples[0].sport_id == "football"


def test_v3_strict_feature_builder_requires_scoped_evidence_key():
    from omegaplus_engine.data.schema_v3 import CanonicalMatchV3

    row = CanonicalMatchV3(
        sport_id="football", match_id="v3-match", competition_id="league",
        competition_name="Example League", country="Example", season="2025",
        round=None, match_date=date(2025, 8, 1),
        kickoff_utc=datetime(2025, 8, 1, 15, tzinfo=timezone.utc),
        date_precision="timestamp", home_team="A", away_team="B",
        home_goals=1, away_goals=0, source="provider",
        retrieved_at_utc=datetime(2026, 1, 1, tzinfo=timezone.utc),
        upstream_source="provider", upstream_source_url="https://example.org/match",
        upstream_licence="CC0",
    )
    unscoped = evidence("v3-match", 1, 18, home="A", away="B", score="1-0")
    dataset = build_v2_feature_dataset(
        [row], availability_evidence={"v3-match": unscoped},
        training_cutoff_utc=datetime(2025, 8, 2, tzinfo=timezone.utc),
    )
    # Unscoped legacy evidence cannot satisfy a v3 composite lookup; fail closed.
    assert dataset.examples == ()
    assert dataset.availability_excluded_targets == 1



def test_feature_builder_rejects_legacy_v2_and_scoped_v3_id_collision():
    from omegaplus_engine.data.schema_v3 import CanonicalMatchV3

    legacy = match("shared-id", 1, "A", "B", 1, 0)
    scoped = CanonicalMatchV3(
        sport_id="football", match_id="shared-id", competition_id="league-1",
        competition_name="Example League", country="Example", season="2025",
        round=None, match_date=date(2025, 8, 1),
        kickoff_utc=datetime(2025, 8, 1, 15, tzinfo=timezone.utc),
        date_precision="timestamp", home_team="A", away_team="B",
        home_goals=1, away_goals=0, source="provider",
        retrieved_at_utc=datetime(2026, 1, 1, tzinfo=timezone.utc),
        upstream_source="provider", upstream_source_url="https://example.org/match",
        upstream_licence="CC0",
    )
    with pytest.raises(ValueError, match="scoped and unscoped"):
        build_v2_feature_dataset([legacy, scoped])

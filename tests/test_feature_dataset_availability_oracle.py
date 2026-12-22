from datetime import date, datetime, timezone

from omegaplus_engine.data.availability_evidence import AvailabilityEvidence
from omegaplus_engine.data.feature_dataset import build_v2_feature_dataset
from omegaplus_engine.data.schema_v2 import CanonicalMatchV2

UTC = timezone.utc


def _match(day: int) -> CanonicalMatchV2:
    home_goals, away_goals = day % 4, (day + 1) % 3
    return CanonicalMatchV2(
        match_id=f"m{day}", competition_id="league-1",
        competition_name="Example League", country="Example", season="2025",
        round=None, match_date=date(2025, 8, day),
        kickoff_utc=datetime(2025, 8, day, 15, tzinfo=UTC),
        date_precision="timestamp", home_team="Home FC", away_team="Away FC",
        home_goals=home_goals, away_goals=away_goals, source="provider-a",
        retrieved_at_utc=datetime(2026, 1, 1, tzinfo=UTC),
        upstream_source="provider", upstream_source_url="https://example.org/match",
        upstream_licence="CC0",
    )


def _evidence(day: int) -> AvailabilityEvidence:
    capture_day = day + ((day * 7) % 5)
    capture_hour = 16 + ((day * 5) % 8)
    return AvailabilityEvidence(
        evidence_id=f"ev-m{day}", match_id=f"m{day}", subject="result",
        source_name="Official archived match page",
        source_url=f"https://example.org/matches/m{day}",
        evidence_class="ARCHIVE_CAPTURE_UPPER_BOUND",
        retrieved_at_utc=datetime(2026, 1, 1, tzinfo=UTC),
        archive_capture_at_utc=datetime(2025, 8, capture_day, capture_hour, tzinfo=UTC),
        content_sha256="a" * 64, parser_version="oracle-test-1",
        review_status="verified", reviewed_at_utc=datetime(2026, 1, 2, tzinfo=UTC),
        reviewer_id="human-reviewer", observed_home_team="Home FC",
        observed_away_team="Away FC",
        observed_score=f"{day % 4}-{(day + 1) % 3}",
    )


def test_point_in_time_builder_matches_independent_deterministic_availability_oracle():
    """Check target and history gates against a separately computed oracle."""
    rows = [_match(day) for day in range(1, 26)]
    evidence = {f"m{day}": _evidence(day) for day in range(1, 26)}
    cutoff = datetime(2025, 8, 24, 23, 59, tzinfo=UTC)

    dataset = build_v2_feature_dataset(
        rows, availability_evidence=evidence, training_cutoff_utc=cutoff
    )

    eligible_ids = {
        match_id for match_id, item in evidence.items()
        if item.availability_bound_at_utc <= cutoff
    }
    assert {item.match_id for item in dataset.examples} == eligible_ids
    assert dataset.availability_excluded_targets == 25 - len(eligible_ids)

    for example in dataset.examples:
        target_day = int(example.match_id[1:])
        target_cutoff = example.kickoff_utc
        expected_history = sum(
            evidence[f"m{prior_day}"].availability_bound_at_utc <= target_cutoff
            for prior_day in range(1, target_day)
        )
        selected_days = [
            prior_day for prior_day in range(1, target_day)
            if evidence[f"m{prior_day}"].availability_bound_at_utc <= target_cutoff
        ][-5:]
        home_overall = example.features["home_team"]["overall"]
        away_overall = example.features["away_team"]["overall"]
        assert home_overall["matches"] == min(expected_history, 5)
        assert home_overall["goals_for_per_match"] == (
            sum(day % 4 for day in selected_days) / len(selected_days) if selected_days else None
        )
        assert home_overall["goals_against_per_match"] == (
            sum((day + 1) % 3 for day in selected_days) / len(selected_days) if selected_days else None
        )
        assert away_overall["goals_for_per_match"] == (
            sum((day + 1) % 3 for day in selected_days) / len(selected_days) if selected_days else None
        )
        assert away_overall["goals_against_per_match"] == (
            sum(day % 4 for day in selected_days) / len(selected_days) if selected_days else None
        )

    expected_excluded_history = sum(
        evidence[f"m{prior_day}"].availability_bound_at_utc
        > datetime(2025, 8, target_day, 15, tzinfo=UTC)
        for target_day in range(1, 26)
        if f"m{target_day}" in eligible_ids
        for prior_day in range(1, target_day)
    )
    assert dataset.availability_excluded_history_observations == expected_excluded_history

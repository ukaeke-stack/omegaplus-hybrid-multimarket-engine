from datetime import datetime, timezone

from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.features.pre_match import build_team_form_features


def row(mid, day, home, away, hg, ag):
    return MatchRecord(
        match_id=mid,
        kickoff_utc=datetime(2025, 8, day, 15, tzinfo=timezone.utc),
        competition="League",
        home_team=home,
        away_team=away,
        home_goals=hg,
        away_goals=ag,
        source="test-source",
        retrieved_at_utc=datetime(2025, 8, 31, tzinfo=timezone.utc),
    )


def test_features_exclude_target_and_future_fixtures():
    history = [
        row("old", 1, "Home FC", "Other", 2, 0),
        row("same-time", 10, "Home FC", "Away FC", 9, 9),
        row("future", 11, "Home FC", "Other", 8, 0),
    ]
    features = build_team_form_features(
        history, home_team="Home FC", away_team="Away FC",
        kickoff_utc=datetime(2025, 8, 10, 15, tzinfo=timezone.utc), window=5,
    )
    home = features["home_team"]["overall"]
    assert home["matches"] == 1
    assert home["goals_for_per_match"] == 2
    assert home["goals_against_per_match"] == 0


def test_venue_features_are_separated():
    history = [
        row("h", 1, "Home FC", "Other", 3, 1),
        row("a", 2, "Other", "Away FC", 0, 2),
    ]
    features = build_team_form_features(
        history, home_team="Home FC", away_team="Away FC",
        kickoff_utc=datetime(2025, 8, 10, 15, tzinfo=timezone.utc),
    )
    assert features["home_team"]["home_venue"]["goals_for_per_match"] == 3
    assert features["away_team"]["away_venue"]["goals_for_per_match"] == 2

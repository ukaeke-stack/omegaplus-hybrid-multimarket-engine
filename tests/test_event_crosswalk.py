from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.data.event_crosswalk import (
    ProviderEvent,
    build_event_crosswalk,
    normalize_team_name,
)
from omegaplus_engine.data.ingest import MatchRecord


UTC = timezone.utc
KICKOFF = datetime(2025, 8, 1, 15, tzinfo=UTC)
RETRIEVED = datetime(2026, 12, 13, 13, tzinfo=UTC)


def match(match_id="canonical-1", home="Manchester United", away="Arsenal", kickoff=KICKOFF):
    return MatchRecord(
        match_id=match_id,
        kickoff_utc=kickoff,
        competition="Premier League",
        home_team=home,
        away_team=away,
        home_goals=2,
        away_goals=1,
        source="wfd",
        retrieved_at_utc=RETRIEVED,
    )


def event(event_id="provider-1", home="Manchester United", away="Arsenal", kickoff=KICKOFF):
    return ProviderEvent(
        provider_event_id=event_id,
        kickoff_utc=kickoff,
        home_team=home,
        away_team=away,
        source="the-odds-api",
    )


def test_normalize_team_name_handles_accents_and_punctuation():
    assert normalize_team_name("Atlético-Madrid") == "atletico madrid"


def test_crosswalk_maps_exact_team_pair_and_kickoff():
    result = build_event_crosswalk([event()], [match()])

    assert len(result.mapped) == 1
    assert result.mapped[0].provider_event_id == "provider-1"
    assert result.mapped[0].canonical_match_id == "canonical-1"
    assert result.mapped[0].kickoff_delta_seconds == 0
    assert result.unmatched_provider_event_ids == ()


def test_crosswalk_supports_explicit_provider_team_aliases():
    result = build_event_crosswalk(
        [event(home="Man Utd")],
        [match()],
        team_aliases={"Man Utd": "Manchester United"},
    )

    assert result.mapped[0].canonical_match_id == "canonical-1"


def test_crosswalk_rejects_home_away_reversal():
    result = build_event_crosswalk(
        [event(home="Arsenal", away="Manchester United")],
        [match()],
    )

    assert result.mapped == ()
    assert result.unmatched_provider_event_ids == ("provider-1",)


def test_crosswalk_rejects_kickoff_outside_tolerance():
    result = build_event_crosswalk(
        [event(kickoff=KICKOFF + timedelta(hours=1))],
        [match()],
    )

    assert result.unmatched_provider_event_ids == ("provider-1",)


def test_crosswalk_fails_on_ambiguous_canonical_candidates():
    with pytest.raises(ValueError, match="multiple canonical fixtures"):
        build_event_crosswalk(
            [event()],
            [
                match("canonical-1"),
                match("canonical-2"),
            ],
        )


def test_crosswalk_can_require_every_event_to_match():
    with pytest.raises(ValueError, match="without canonical fixture"):
        build_event_crosswalk(
            [event(home="Unknown FC")],
            [match()],
            require_complete=True,
        )


def test_crosswalk_rejects_duplicate_provider_event_ids():
    with pytest.raises(ValueError, match="duplicate provider event"):
        build_event_crosswalk(
            [event(), event()],
            [match()],
        )


def test_crosswalk_rejects_duplicate_canonical_ids():
    with pytest.raises(ValueError, match="canonical match IDs must be unique"):
        build_event_crosswalk(
            [event()],
            [match("duplicate"), match("duplicate")],
        )

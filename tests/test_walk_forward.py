from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.data.availability import ResultAvailability
from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.data.schema_v2 import CanonicalResultVersion
from omegaplus_engine.evaluation.walk_forward import (
    FixtureContext,
    generate_walk_forward_forecasts,
)


BASE = datetime(2024, 1, 1, tzinfo=timezone.utc)


def match(match_id, day, home_goals=1, away_goals=0):
    kickoff = BASE + timedelta(days=day)
    return MatchRecord(
        match_id=match_id,
        kickoff_utc=kickoff,
        competition="League",
        home_team=f"Home {match_id}",
        away_team=f"Away {match_id}",
        home_goals=home_goals,
        away_goals=away_goals,
        source="test",
        retrieved_at_utc=kickoff + timedelta(hours=1),
    )


def test_walk_forward_uses_only_strictly_prior_matches_and_hides_target_score():
    history = [match("m1", 1), match("m2", 2), match("same-time", 3)]
    fixtures = [match("target", 3, 4, 3), match("later", 4)]

    def predictor(prior, fixture):
        assert isinstance(fixture, FixtureContext)
        assert not hasattr(fixture, "home_goals")
        assert not hasattr(fixture, "away_goals")
        assert all(row.kickoff_utc < fixture.kickoff_utc for row in prior)
        return {"over_2_5": 0.25}

    results = generate_walk_forward_forecasts(history, fixtures, predictor=predictor)
    assert [row.match_id for row in results] == ["target", "later"]
    assert results[0].training_rows == 2
    assert results[0].actual_home_goals == 4
    assert results[1].training_rows == 4


def test_same_kickoff_fixtures_do_not_leak_into_each_other():
    history = [match("prior", 1)]
    fixtures = [match("b", 2), match("a", 2)]
    seen = []

    def predictor(prior, fixture):
        seen.append((fixture.match_id, tuple(row.match_id for row in prior)))
        return {"home": 0.4, "draw": 0.3, "away": 0.3}

    generate_walk_forward_forecasts(history, fixtures, predictor=predictor)
    assert seen == [("a", ("prior",)), ("b", ("prior",))]


def test_insufficient_prior_history_fails_closed():
    with pytest.raises(ValueError, match="prior rows"):
        generate_walk_forward_forecasts(
            [match("later-history", 5)],
            [match("target", 3)],
            predictor=lambda prior, fixture: {"over": 0.5},
        )


def test_duplicate_ids_and_invalid_minimum_are_rejected():
    with pytest.raises(ValueError, match="duplicate"):
        generate_walk_forward_forecasts(
            [match("duplicate", 1), match("duplicate", 2)],
            [match("target", 3)],
            predictor=lambda prior, fixture: {"over": 0.5},
        )
    with pytest.raises(ValueError, match="positive integer"):
        generate_walk_forward_forecasts(
            [match("prior", 1)],
            [match("target", 2)],
            predictor=lambda prior, fixture: {"over": 0.5},
            minimum_training_rows=0,
        )


def test_prior_validation_fixtures_expand_history_only_after_result_available():
    history = [match("prior", 1)]
    fixtures = [match("first", 2), match("second", 3)]
    seen = []

    def predictor(prior, fixture):
        seen.append((fixture.match_id, tuple(row.match_id for row in prior)))
        return {"over_2_5": 0.5}

    generate_walk_forward_forecasts(history, fixtures, predictor=predictor)
    assert seen == [
        ("first", ("prior",)),
        ("second", ("prior", "first")),
    ]


def test_naive_retrieval_timestamp_is_rejected():
    bad = match("bad", 1)
    bad = MatchRecord(
        match_id=bad.match_id, kickoff_utc=bad.kickoff_utc,
        competition=bad.competition, home_team=bad.home_team,
        away_team=bad.away_team, home_goals=bad.home_goals,
        away_goals=bad.away_goals, source=bad.source,
        retrieved_at_utc=bad.retrieved_at_utc.replace(tzinfo=None),
    )
    with pytest.raises(ValueError, match="timezone-naive retrieval"):
        generate_walk_forward_forecasts(
            [bad], [match("target", 2)],
            predictor=lambda prior, fixture: {"over_2_5": 0.5},
        )



def availability_row(match_id, version, available_at, retrieved_at):
    return ResultAvailability(
        match_id=match_id,
        version_id=version,
        result_available_at_utc=available_at,
        retrieved_at_utc=retrieved_at,
        availability_method="archived_observation",
        evidence_ref=f"https://archive.example/{match_id}/{version}",
        provider="test-provider",
    )


def test_strict_walk_forward_uses_public_availability_not_bulk_retrieval_time():
    prior = match("prior", 1, 3, 0)
    target = match("target", 3, 0, 0)
    ledger = [availability_row(
        "prior", "v1", BASE + timedelta(days=1, hours=2),
        BASE + timedelta(days=30),
    )]
    observed = []

    def predictor(rows, fixture):
        observed.append(tuple((row.match_id, row.home_goals) for row in rows))
        return {"over_2_5": 0.7}

    result = generate_walk_forward_forecasts(
        [prior], [target], predictor=predictor,
        availability_ledger=ledger,
        result_versions=[CanonicalResultVersion("prior", "v1", 3, 0)],
        require_result_availability=True,
    )
    assert result[0].training_rows == 1
    assert observed == [(("prior", 3),)]


def test_strict_walk_forward_excludes_result_without_public_availability_evidence():
    with pytest.raises(ValueError, match="prior rows"):
        generate_walk_forward_forecasts(
            [match("prior", 1)], [match("target", 3)],
            predictor=lambda rows, fixture: {"over_2_5": 0.5},
            availability_ledger=[], require_result_availability=True,
        )


def test_strict_walk_forward_uses_corrected_score_visible_at_each_cutoff():
    prior = match("prior", 1, 1, 0)
    early = match("early", 3)
    late = match("late", 5)
    ledger = [
        availability_row("prior", "v1", BASE + timedelta(days=1, hours=2), BASE + timedelta(days=30)),
        availability_row("prior", "v2", BASE + timedelta(days=4, hours=2), BASE + timedelta(days=30)),
    ]
    snapshots = [
        CanonicalResultVersion("prior", "v1", 1, 0),
        CanonicalResultVersion("prior", "v2", 4, 0),
    ]
    observed = []

    def predictor(rows, fixture):
        observed.append((fixture.match_id, tuple(row.home_goals for row in rows)))
        return {"over_2_5": 0.5}

    generate_walk_forward_forecasts(
        [prior], [early, late], predictor=predictor,
        availability_ledger=ledger, result_versions=snapshots,
        require_result_availability=True,
    )
    assert observed == [("early", (1,)), ("late", (4,))]


def test_strict_walk_forward_requires_snapshot_for_visible_corrected_version():
    ledger = [
        availability_row("prior", "v1", BASE + timedelta(days=1), BASE + timedelta(days=30)),
        availability_row("prior", "v2", BASE + timedelta(days=4), BASE + timedelta(days=30)),
    ]
    with pytest.raises(ValueError, match="missing score snapshot"):
        generate_walk_forward_forecasts(
            [match("prior", 1)], [match("target", 5)],
            predictor=lambda rows, fixture: {"over_2_5": 0.5},
            availability_ledger=ledger, require_result_availability=True,
        )



def test_strict_walk_forward_requires_snapshot_even_for_single_version():
    ledger = [
        availability_row(
            "prior", "v1", BASE + timedelta(days=1),
            BASE + timedelta(days=30),
        )
    ]
    with pytest.raises(ValueError, match="missing score snapshot"):
        generate_walk_forward_forecasts(
            [match("prior", 1)], [match("target", 3)],
            predictor=lambda rows, fixture: {"over_2_5": 0.5},
            availability_ledger=ledger, require_result_availability=True,
        )

def test_strict_walk_forward_requires_availability_ledger():
    with pytest.raises(ValueError, match="requires availability_ledger"):
        generate_walk_forward_forecasts(
            [match("prior", 1)], [match("target", 2)],
            predictor=lambda rows, fixture: {"over_2_5": 0.5},
            require_result_availability=True,
        )

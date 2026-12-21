from datetime import datetime, timezone

import pytest

from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.models.expected_goals import fit_expected_goals_model


def match(mid, day, home, away, hg, ag, comp="League", retrieved=None):
    kickoff = datetime(2025, 8, day, 15, tzinfo=timezone.utc)
    observed = retrieved or datetime(2025, 8, min(day + 1, 9), 15, tzinfo=timezone.utc)
    return MatchRecord(mid, kickoff, comp, home, away, hg, ag, "test", observed)


def training_rows():
    return [
        match("1", 1, "A", "B", 2, 1),
        match("2", 2, "B", "A", 0, 2),
        match("3", 3, "A", "C", 3, 0),
        match("4", 4, "C", "B", 1, 2),
        match("5", 5, "B", "C", 1, 1),
    ]


def test_fit_excludes_cutoff_and_future_rows():
    model = fit_expected_goals_model(
        training_rows() + [match("same", 10, "A", "B", 9, 9)],
        fit_cutoff_utc=datetime(2025, 8, 10, 15, tzinfo=timezone.utc),
    )
    assert model.training_rows == 5


def test_prediction_is_positive_and_shrunk():
    model = fit_expected_goals_model(
        training_rows(), fit_cutoff_utc=datetime(2025, 8, 10, tzinfo=timezone.utc)
    )
    pred = model.predict(home_team="A", away_team="B", competition="League")
    assert pred["home_expected_goals"] > 0
    assert pred["away_expected_goals"] > 0
    assert pred["training_rows"] == 5
    assert pred["competition_prior"] == "competition"


def test_unknown_competition_uses_global_fallback():
    model = fit_expected_goals_model(
        training_rows(), fit_cutoff_utc=datetime(2025, 8, 10, tzinfo=timezone.utc)
    )
    assert model.predict(
        home_team="X", away_team="Y", competition="Unknown"
    )["competition_prior"] == "global_fallback"


def test_fit_excludes_outcomes_first_retrieved_after_cutoff():
    rows = training_rows()
    rows.append(
        match(
            "late-observed",
            6,
            "A",
            "B",
            8,
            0,
            retrieved=datetime(2025, 8, 11, 0, tzinfo=timezone.utc),
        )
    )
    model = fit_expected_goals_model(
        rows, fit_cutoff_utc=datetime(2025, 8, 10, 15, tzinfo=timezone.utc)
    )
    assert model.training_rows == 5


def test_fit_rejects_naive_record_timestamps():
    bad = MatchRecord(
        "naive",
        datetime(2025, 8, 1, 15),
        "League",
        "A",
        "B",
        1,
        0,
        "test",
        datetime(2025, 8, 2, 15, tzinfo=timezone.utc),
    )
    with pytest.raises(ValueError, match="kickoff_utc must be timezone-aware"):
        fit_expected_goals_model(
            [bad], fit_cutoff_utc=datetime(2025, 8, 10, tzinfo=timezone.utc)
        )


def test_fit_rejects_retrieval_timestamp_before_kickoff():
    bad = match(
        "bad-retrieval",
        2,
        "A",
        "B",
        1,
        0,
        retrieved=datetime(2025, 8, 1, tzinfo=timezone.utc),
    )
    with pytest.raises(ValueError, match="precedes kickoff"):
        fit_expected_goals_model(
            [bad], fit_cutoff_utc=datetime(2025, 8, 10, tzinfo=timezone.utc)
        )


def test_fit_requires_observed_results_before_cutoff():
    late = [
        match(
            f"late-{day}",
            day,
            "A",
            "B",
            1,
            0,
            retrieved=datetime(2025, 8, 11, tzinfo=timezone.utc),
        )
        for day in range(1, 6)
    ]
    with pytest.raises(ValueError, match="observed results"):
        fit_expected_goals_model(
            late, fit_cutoff_utc=datetime(2025, 8, 10, tzinfo=timezone.utc)
        )


def test_rejects_naive_cutoff_and_empty_history():
    with pytest.raises(ValueError, match="timezone-aware"):
        fit_expected_goals_model([], fit_cutoff_utc=datetime(2025, 8, 10))
    with pytest.raises(ValueError, match="observed results"):
        fit_expected_goals_model(
            [], fit_cutoff_utc=datetime(2025, 8, 10, tzinfo=timezone.utc)
        )

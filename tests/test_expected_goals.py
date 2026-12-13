from datetime import datetime, timezone

import pytest

from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.models.expected_goals import fit_expected_goals_model


def match(mid, day, home, away, hg, ag, comp="League"):
    kickoff = datetime(2025, 8, day, 15, tzinfo=timezone.utc)
    return MatchRecord(
        mid,
        kickoff,
        comp,
        home,
        away,
        hg,
        ag,
        "test",
        kickoff.replace(hour=16),
    )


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
        training_rows(),
        fit_cutoff_utc=datetime(2025, 8, 10, tzinfo=timezone.utc),
    )
    pred = model.predict(home_team="A", away_team="B", competition="League")
    assert pred["home_expected_goals"] > 0
    assert pred["away_expected_goals"] > 0
    assert pred["training_rows"] == 5
    assert pred["competition_prior"] == "competition"


def test_unknown_competition_uses_global_fallback():
    model = fit_expected_goals_model(
        training_rows(),
        fit_cutoff_utc=datetime(2025, 8, 10, tzinfo=timezone.utc),
    )
    pred = model.predict(home_team="X", away_team="Y", competition="Unknown")
    assert pred["competition_prior"] == "global_fallback"


def test_rejects_naive_cutoff_and_empty_history():
    with pytest.raises(ValueError, match="timezone-aware"):
        fit_expected_goals_model([], fit_cutoff_utc=datetime(2025, 8, 10))
    with pytest.raises(ValueError, match="no historical fixtures"):
        fit_expected_goals_model(
            [],
            fit_cutoff_utc=datetime(2025, 8, 10, tzinfo=timezone.utc),
        )


def test_results_retrieved_after_cutoff_are_excluded_from_training():
    rows = training_rows()
    late = match("late", 6, "A", "B", 0, 9)
    late = MatchRecord(
        late.match_id,
        late.kickoff_utc,
        late.competition,
        late.home_team,
        late.away_team,
        late.home_goals,
        late.away_goals,
        late.source,
        datetime(2025, 8, 11, tzinfo=timezone.utc),
    )
    model = fit_expected_goals_model(
        rows + [late],
        fit_cutoff_utc=datetime(2025, 8, 10, tzinfo=timezone.utc),
    )
    assert model.training_rows == 5
    assert model.excluded_unavailable_rows == 1


def test_duplicate_match_ids_and_naive_record_times_are_rejected():
    rows = training_rows()
    cutoff = datetime(2025, 8, 10, tzinfo=timezone.utc)
    with pytest.raises(ValueError, match="unique"):
        fit_expected_goals_model(rows + [rows[0]], fit_cutoff_utc=cutoff)

    invalid = rows[0]
    rows[0] = MatchRecord(
        invalid.match_id,
        invalid.kickoff_utc.replace(tzinfo=None),
        invalid.competition,
        invalid.home_team,
        invalid.away_team,
        invalid.home_goals,
        invalid.away_goals,
        invalid.source,
        invalid.retrieved_at_utc,
    )
    with pytest.raises(ValueError, match="naive kickoff"):
        fit_expected_goals_model(rows, fit_cutoff_utc=cutoff)


def test_naive_result_retrieval_and_retrieval_before_kickoff_are_rejected():
    cutoff = datetime(2025, 8, 10, tzinfo=timezone.utc)
    row = training_rows()[0]
    naive_retrieval = MatchRecord(
        row.match_id,
        row.kickoff_utc,
        row.competition,
        row.home_team,
        row.away_team,
        row.home_goals,
        row.away_goals,
        row.source,
        row.retrieved_at_utc.replace(tzinfo=None),
    )
    with pytest.raises(ValueError, match="naive result retrieval"):
        fit_expected_goals_model([naive_retrieval], fit_cutoff_utc=cutoff)

    early_retrieval = MatchRecord(
        row.match_id,
        row.kickoff_utc,
        row.competition,
        row.home_team,
        row.away_team,
        row.home_goals,
        row.away_goals,
        row.source,
        row.kickoff_utc.replace(hour=14),
    )
    with pytest.raises(ValueError, match="retrieved before kickoff"):
        fit_expected_goals_model([early_retrieval], fit_cutoff_utc=cutoff)


def test_result_retrieved_exactly_at_cutoff_is_not_available():
    row = training_rows()[0]
    cutoff = datetime(2025, 8, 10, tzinfo=timezone.utc)
    unavailable = MatchRecord(
        row.match_id,
        row.kickoff_utc,
        row.competition,
        row.home_team,
        row.away_team,
        row.home_goals,
        row.away_goals,
        row.source,
        cutoff,
    )
    with pytest.raises(ValueError, match="no historical fixtures"):
        fit_expected_goals_model([unavailable], fit_cutoff_utc=cutoff)

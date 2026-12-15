from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.models.attack_defence_expected_goals import fit_attack_defence_expected_goals_model

UTC = timezone.utc
CUTOFF = datetime(2026, 1, 1, tzinfo=UTC)


def rows():
    teams = ["A", "B", "C", "D"]
    result = []
    for day in range(1, 41):
        home = teams[(day - 1) % 4]
        away = teams[day % 4]
        hg = 2 if home in {"A", "B"} else 1
        ag = 1 if away in {"A", "B"} else 0
        kickoff = CUTOFF - timedelta(days=day)
        result.append(MatchRecord(
            f"m{day}", kickoff, "League", home, away, hg, ag,
            "synthetic-test", kickoff + timedelta(hours=2), kickoff + timedelta(hours=2),
        ))
    return result


def test_fits_team_effects_and_returns_positive_expected_goals():
    model = fit_attack_defence_expected_goals_model(
        rows(), fit_cutoff_utc=CUTOFF, competition="League"
    )
    prediction = model.predict(home_team="A", away_team="D")
    assert model.converged is True
    assert model.training_rows == 40
    assert prediction["home_expected_goals"] > 0
    assert prediction["away_expected_goals"] > 0
    assert prediction["method"] == "regularized_team_attack_defence_poisson"


def test_excludes_future_and_late_available_results():
    history = rows()
    future = MatchRecord("future", CUTOFF, "League", "A", "B", 8, 0, "test", CUTOFF, CUTOFF)
    late = MatchRecord("late", CUTOFF - timedelta(days=1), "League", "A", "B", 8, 0, "test", CUTOFF, CUTOFF)
    model = fit_attack_defence_expected_goals_model(
        history + [future, late], fit_cutoff_utc=CUTOFF, competition="League"
    )
    assert model.training_rows == 40


def test_rejects_insufficient_history_and_bad_cutoff():
    with pytest.raises(ValueError, match="at least 20"):
        fit_attack_defence_expected_goals_model(
            rows()[:10], fit_cutoff_utc=CUTOFF, competition="League"
        )
    with pytest.raises(ValueError, match="timezone-aware"):
        fit_attack_defence_expected_goals_model(
            rows(), fit_cutoff_utc=datetime(2026, 1, 1), competition="League"
        )


def test_unknown_team_uses_neutral_team_effects():
    model = fit_attack_defence_expected_goals_model(
        rows(), fit_cutoff_utc=CUTOFF, competition="League"
    )
    prediction = model.predict(home_team="Unknown A", away_team="Unknown B")
    assert prediction["home_expected_goals"] > 0
    assert prediction["away_expected_goals"] > 0



def test_retrieval_time_does_not_replace_historical_availability():
    history = rows()
    history = [
        MatchRecord(
            row.match_id, row.kickoff_utc, row.competition, row.home_team,
            row.away_team, row.home_goals, row.away_goals, row.source,
            CUTOFF + timedelta(days=30), row.result_available_at_utc,
        )
        for row in history
    ]
    model = fit_attack_defence_expected_goals_model(
        history, fit_cutoff_utc=CUTOFF, competition="League"
    )
    assert model.training_rows == 40


def test_missing_result_availability_is_not_inferred_from_retrieval():
    history = rows()
    history = [
        MatchRecord(
            row.match_id, row.kickoff_utc, row.competition, row.home_team,
            row.away_team, row.home_goals, row.away_goals, row.source,
            row.retrieved_at_utc, None,
        )
        for row in history
    ]
    with pytest.raises(ValueError, match="evidenced pre-cutoff"):
        fit_attack_defence_expected_goals_model(
            history, fit_cutoff_utc=CUTOFF, competition="League"
        )

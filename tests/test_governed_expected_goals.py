from datetime import datetime, timezone, timedelta

import pytest

from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.models.governed_expected_goals import (
    GovernedExpectedGoalsInputs,
    fit_governed_expected_goals,
)

DATASET_FP = "a" * 64
AUDIT_FP = "b" * 64
CUTOFF = datetime(2025, 9, 1, tzinfo=timezone.utc)


def rows():
    base = datetime(2025, 8, 1, 15, tzinfo=timezone.utc)
    fixtures = [
        ("m1", "A", "B", 2, 1), ("m2", "B", "A", 0, 2),
        ("m3", "A", "C", 3, 0), ("m4", "C", "B", 1, 2),
        ("m5", "B", "C", 1, 1), ("m6", "C", "A", 2, 1),
    ]
    return tuple(
        MatchRecord(mid, base + timedelta(days=i), "League", home, away,
                    hg, ag, "test", base + timedelta(days=10))
        for i, (mid, home, away, hg, ag) in enumerate(fixtures)
    )


def inputs(records=None, **overrides):
    values = dict(
        training_records=rows() if records is None else records,
        dataset_fingerprint=DATASET_FP,
        readiness_audit_fingerprint=AUDIT_FP,
        fit_cutoff_utc=CUTOFF,
    )
    values.update(overrides)
    return GovernedExpectedGoalsInputs(**values)


def test_requires_explicit_training_approval():
    with pytest.raises(PermissionError, match="training_authorized"):
        fit_governed_expected_goals(inputs(), minimum_rows=5)


def test_fits_team_attack_defence_candidate_and_fingerprints():
    candidate = fit_governed_expected_goals(
        inputs(), training_authorized=True, minimum_rows=5
    )
    assert candidate.training_rows == 6
    assert candidate.fitted_parameter_families == (
        "competition_goal_priors", "venue_split_team_attack",
        "venue_split_team_defence",
    )
    assert len(candidate.training_fingerprint) == 64
    assert candidate.evaluation_authorized is False
    assert candidate.forecasting_authorized is False
    assert candidate.production_authorized is False
    prediction = candidate.predict(home_team="A", away_team="B", competition="League")
    assert prediction["home_expected_goals"] > 0
    assert prediction["away_expected_goals"] > 0


def test_rejects_duplicate_ids_and_non_chronological_rows():
    valid = rows()
    duplicate = valid[:-1] + (valid[0],)
    with pytest.raises(ValueError, match="unique"):
        fit_governed_expected_goals(inputs(duplicate), training_authorized=True, minimum_rows=5)
    shuffled = (valid[1], valid[0], *valid[2:])
    with pytest.raises(ValueError, match="chronologically"):
        fit_governed_expected_goals(inputs(shuffled), training_authorized=True, minimum_rows=5)


def test_rejects_cutoff_leakage_and_naive_cutoff():
    future = rows()[:-1] + (
        MatchRecord("future", CUTOFF, "League", "A", "B", 2, 2, "test", CUTOFF),
    )
    with pytest.raises(ValueError, match="before fit cutoff"):
        fit_governed_expected_goals(inputs(future), training_authorized=True, minimum_rows=5)
    with pytest.raises(ValueError, match="timezone-aware"):
        fit_governed_expected_goals(
            inputs(fit_cutoff_utc=datetime(2025, 9, 1)),
            training_authorized=True, minimum_rows=5,
        )


def test_rejects_training_result_retrieved_at_or_after_cutoff():
    valid = rows()
    late = valid[:-1] + (
        MatchRecord("late", valid[-1].kickoff_utc, "League", "C", "A", 2, 1,
                    "test", CUTOFF),
    )
    with pytest.raises(ValueError, match="not available before fit cutoff"):
        fit_governed_expected_goals(
            inputs(late), training_authorized=True, minimum_rows=5
        )


def test_rejects_bad_fingerprints_scope_and_downstream_permissions():
    with pytest.raises(ValueError, match="fingerprint"):
        fit_governed_expected_goals(
            inputs(dataset_fingerprint="bad"), training_authorized=True, minimum_rows=5
        )
    with pytest.raises(ValueError, match="Over 2.5"):
        fit_governed_expected_goals(
            inputs(market_scope="btts"), training_authorized=True, minimum_rows=5
        )
    with pytest.raises(ValueError, match="downstream"):
        fit_governed_expected_goals(
            inputs(forecasting_authorized=True), training_authorized=True, minimum_rows=5
        )

from datetime import datetime, timezone
import pytest
from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.data.source_registry import DataSource
from omegaplus_engine.models.expected_goals import fit_expected_goals_model

def match(mid, day, home, away, hg, ag, comp="League"):
    return MatchRecord(mid, datetime(2025, 8, day, 15, tzinfo=timezone.utc), comp, home, away, hg, ag, "test", datetime(2025, 9, 1, tzinfo=timezone.utc))

def registry(**overrides):
    source = DataSource("test", "Synthetic test provider", "manual", enabled=True, training_approved=True, **overrides)
    return {"test": source}

def training_rows():
    return [match("1",1,"A","B",2,1), match("2",2,"B","A",0,2), match("3",3,"A","C",3,0), match("4",4,"C","B",1,2), match("5",5,"B","C",1,1)]

def test_fit_excludes_cutoff_and_future_rows():
    model = fit_expected_goals_model(training_rows() + [match("same",10,"A","B",9,9)], fit_cutoff_utc=datetime(2025,8,10,15,tzinfo=timezone.utc), source_registry=registry())
    assert model.training_rows == 5

def test_prediction_is_positive_and_shrunk():
    model = fit_expected_goals_model(training_rows(), fit_cutoff_utc=datetime(2025,8,10,tzinfo=timezone.utc), source_registry=registry())
    pred = model.predict(home_team="A", away_team="B", competition="League")
    assert pred["home_expected_goals"] > 0 and pred["away_expected_goals"] > 0
    assert pred["training_rows"] == 5 and pred["competition_prior"] == "competition"

def test_unknown_competition_uses_global_fallback():
    model = fit_expected_goals_model(training_rows(), fit_cutoff_utc=datetime(2025,8,10,tzinfo=timezone.utc), source_registry=registry())
    assert model.predict(home_team="X",away_team="Y",competition="Unknown")["competition_prior"] == "global_fallback"

def test_rejects_naive_cutoff_and_empty_history():
    with pytest.raises(ValueError, match="timezone-aware"): fit_expected_goals_model([], fit_cutoff_utc=datetime(2025,8,10), source_registry=registry())
    with pytest.raises(ValueError, match="no historical fixtures"): fit_expected_goals_model([], fit_cutoff_utc=datetime(2025,8,10,tzinfo=timezone.utc), source_registry=registry())

def test_fit_requires_source_registry():
    with pytest.raises(ValueError, match="source_registry"):
        fit_expected_goals_model(training_rows(), fit_cutoff_utc=datetime(2025,8,10,tzinfo=timezone.utc), source_registry={})


def test_fit_rejects_unregistered_source():
    with pytest.raises(ValueError, match="unregistered source"):
        fit_expected_goals_model(training_rows(), fit_cutoff_utc=datetime(2025,8,10,tzinfo=timezone.utc), source_registry={"other": DataSource("other", "Other synthetic provider", "manual", enabled=True, training_approved=True)})


@pytest.mark.parametrize("enabled,approved,exception", [
    (False, True, PermissionError),
    (True, False, PermissionError),
])
def test_fit_rejects_disabled_or_unapproved_source(enabled, approved, exception):
    source = DataSource("test", "Synthetic test provider", "manual", enabled=enabled, training_approved=approved)
    with pytest.raises(exception):
        fit_expected_goals_model(training_rows(), fit_cutoff_utc=datetime(2025,8,10,tzinfo=timezone.utc), source_registry={"test": source})


def test_training_fingerprint_is_deterministic_and_exposed():
    cutoff = datetime(2025,8,10,tzinfo=timezone.utc)
    first = fit_expected_goals_model(training_rows(), fit_cutoff_utc=cutoff, source_registry=registry())
    second = fit_expected_goals_model(training_rows(), fit_cutoff_utc=cutoff, source_registry=registry())
    assert first.training_fingerprint == second.training_fingerprint
    assert len(first.training_fingerprint) == 64
    assert first.predict(home_team="A", away_team="B", competition="League")["training_fingerprint"] == first.training_fingerprint

from dataclasses import replace
from datetime import datetime, timezone
import pytest
from omegaplus_engine.labels.dixon_coles_training_inputs import GovernedDixonColesTrainingInputs
from omegaplus_engine.models.dixon_coles_fit import DixonColesTrainingObservation
from omegaplus_engine.models.dixon_coles_governed_fit import fit_governed_dixon_coles_candidate
UTC = timezone.utc
CUTOFF = datetime(2025, 2, 1, tzinfo=UTC)

def governed_inputs(count=120):
    scores = [(0, 0), (1, 0), (0, 1), (1, 1), (2, 1), (1, 2), (2, 0), (0, 2)]
    rows = tuple(DixonColesTrainingObservation(
        kickoff_utc=datetime(2025, 1, 1 + (i % 28), tzinfo=UTC),
        home_goals=scores[i % len(scores)][0], away_goals=scores[i % len(scores)][1],
        home_expected_goals=1.45, away_expected_goals=1.10) for i in range(count))
    return GovernedDixonColesTrainingInputs(
        observations=rows, dataset_fingerprint="a" * 64,
        readiness_audit_fingerprint="b" * 64, fit_cutoff_utc=CUTOFF,
        source_example_count=count)

def test_candidate_fit_is_provenance_linked_and_not_production_authorized():
    artifact = fit_governed_dixon_coles_candidate(governed_inputs(), fit_cutoff_utc=CUTOFF)
    assert artifact.rho_fit.converged
    assert artifact.rho_fit.training_rows == 120
    assert artifact.dataset_fingerprint == "a" * 64
    assert artifact.readiness_audit_fingerprint == "b" * 64
    assert artifact.fit_stage == "candidate_only"
    assert artifact.team_strengths_fitted is False
    assert artifact.evaluation_authorized is False
    assert artifact.forecasting_authorized is False
    assert artifact.production_authorized is False
    assert len(artifact.artifact_fingerprint) == 64

def test_candidate_artifact_fingerprint_is_reproducible():
    first = fit_governed_dixon_coles_candidate(governed_inputs(), fit_cutoff_utc=CUTOFF)
    second = fit_governed_dixon_coles_candidate(governed_inputs(), fit_cutoff_utc=CUTOFF)
    assert first.artifact_fingerprint == second.artifact_fingerprint
    assert first.rho_fit.rho == pytest.approx(second.rho_fit.rho)

def test_rejects_cutoff_mismatch_and_insufficient_training_rows():
    with pytest.raises(ValueError, match="does not match"):
        fit_governed_dixon_coles_candidate(governed_inputs(),
            fit_cutoff_utc=datetime(2025, 2, 2, tzinfo=UTC))
    with pytest.raises(ValueError, match="at least 100"):
        fit_governed_dixon_coles_candidate(governed_inputs(20), fit_cutoff_utc=CUTOFF)

def test_rejects_inconsistent_input_count_and_market_scope():
    inputs = replace(governed_inputs(), source_example_count=119)
    with pytest.raises(ValueError, match="count does not match"):
        fit_governed_dixon_coles_candidate(inputs, fit_cutoff_utc=CUTOFF)
    inputs = replace(governed_inputs(), market_scope="match_winner")
    with pytest.raises(ValueError, match="Over 2.5"):
        fit_governed_dixon_coles_candidate(inputs, fit_cutoff_utc=CUTOFF)
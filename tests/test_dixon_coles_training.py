from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.data.source_registry import DataSource
from omegaplus_engine.labels.dixon_coles_training_inputs import (
    GovernedDixonColesTrainingInputs,
)
from omegaplus_engine.models.dixon_coles_fit import DixonColesTrainingObservation
from omegaplus_engine.models.dixon_coles_training import fit_governed_dixon_coles

UTC = timezone.utc
CUTOFF = datetime(2025, 6, 1, tzinfo=UTC)
SOURCE = DataSource(source_id="test-dixon-source", provider_name="Synthetic test source",
                    source_type="public_dataset", enabled=True, training_approved=True)


def governed_inputs(count=120):
    scores = ((0, 0), (1, 0), (0, 1), (1, 1), (2, 1), (1, 2), (2, 0), (0, 2))
    rows = tuple(
        DixonColesTrainingObservation(
            kickoff_utc=datetime(2025, 1, 1, tzinfo=UTC) + timedelta(days=i),
            home_goals=scores[i % len(scores)][0],
            away_goals=scores[i % len(scores)][1],
            home_expected_goals=1.45,
            away_expected_goals=1.15,
        )
        for i in range(count)
    )
    return GovernedDixonColesTrainingInputs(
        observations=rows,
        dataset_fingerprint="a" * 64,
        readiness_audit_fingerprint="b" * 64,
        fit_cutoff_utc=CUTOFF,
        source_example_count=count,
        training_match_ids=tuple(f"match-{i}" for i in range(count)),
        row_sources={f"match-{i}": SOURCE.source_id for i in range(count)},
        source_registry={SOURCE.source_id: SOURCE},
    )


def test_requires_explicit_training_approval():
    with pytest.raises(PermissionError, match="explicit training_authorized"):
        fit_governed_dixon_coles(governed_inputs())


def test_fits_only_chronological_governed_train_observations():
    result = fit_governed_dixon_coles(governed_inputs(), training_authorized=True)
    assert result.fit.converged is True
    assert result.fit.training_rows == 120
    assert result.fit.fit_cutoff_utc == CUTOFF
    assert result.first_training_kickoff_utc < result.last_training_kickoff_utc
    assert result.last_training_kickoff_utc < CUTOFF
    assert result.dataset_fingerprint == "a" * 64
    assert result.readiness_audit_fingerprint == "b" * 64
    assert len(result.training_fingerprint) == 64
    assert result.training_authorized is True
    assert result.evaluation_authorized is False
    assert result.forecasting_authorized is False
    assert result.production_authorized is False


def test_rejects_insufficient_rows_and_count_mismatch():
    with pytest.raises(ValueError, match="at least 100"):
        fit_governed_dixon_coles(governed_inputs(99), training_authorized=True)
    data = governed_inputs()
    with pytest.raises(ValueError, match="count does not match"):
        fit_governed_dixon_coles(
            replace(data, source_example_count=119), training_authorized=True
        )


def test_rejects_non_chronological_rows():
    data = governed_inputs()
    rows = list(data.observations)
    rows[0], rows[1] = rows[1], rows[0]
    with pytest.raises(ValueError, match="chronologically ordered"):
        fit_governed_dixon_coles(
            replace(data, observations=tuple(rows)), training_authorized=True
        )


def test_rejects_cutoff_leakage_and_downstream_authorization():
    data = governed_inputs()
    rows = list(data.observations)
    rows[-1] = replace(rows[-1], kickoff_utc=CUTOFF)
    with pytest.raises(ValueError, match="strictly before"):
        fit_governed_dixon_coles(
            replace(data, observations=tuple(rows)), training_authorized=True
        )
    with pytest.raises(ValueError, match="unexpected downstream authorization"):
        fit_governed_dixon_coles(
            replace(data, forecasting_authorized=True), training_authorized=True
        )


def test_rejects_non_converged_optimizer():
    with pytest.raises(ArithmeticError, match="did not converge"):
        fit_governed_dixon_coles(
            governed_inputs(), training_authorized=True, max_iterations=1
        )


def test_rejects_missing_unregistered_disabled_and_unapproved_fit_sources():
    data = governed_inputs()
    with pytest.raises(PermissionError, match="source_registry is required"):
        fit_governed_dixon_coles(replace(data, source_registry=None), training_authorized=True)
    with pytest.raises(PermissionError, match="missing or mismatched"):
        fit_governed_dixon_coles(replace(data, source_registry={}), training_authorized=True)
    disabled = DataSource(source_id="disabled", provider_name="Test", source_type="public_dataset", enabled=False, training_approved=True)
    with pytest.raises(PermissionError, match="is disabled"):
        fit_governed_dixon_coles(replace(data, row_sources={k: "disabled" for k in data.training_match_ids}, source_registry={"disabled": disabled}), training_authorized=True)
    unapproved = DataSource(source_id="unapproved", provider_name="Test", source_type="public_dataset", enabled=True, training_approved=False)
    with pytest.raises(PermissionError, match="not approved for model training"):
        fit_governed_dixon_coles(replace(data, row_sources={k: "unapproved" for k in data.training_match_ids}, source_registry={"unapproved": unapproved}), training_authorized=True)
    with pytest.raises(PermissionError, match="exactly one approved source"):
        fit_governed_dixon_coles(replace(data, row_sources={}), training_authorized=True)

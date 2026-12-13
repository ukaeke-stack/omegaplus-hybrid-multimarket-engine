from datetime import datetime, timedelta, timezone

from omegaplus_engine.data.availability import ResultAvailability
from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.evaluation.experiment import run_validation_experiment


BASE = datetime(2023, 1, 1, tzinfo=timezone.utc)


def record(match_id, day, home, away, hg, ag):
    kickoff = BASE + timedelta(days=day)
    return MatchRecord(
        match_id=match_id, kickoff_utc=kickoff, competition="League",
        home_team=home, away_team=away, home_goals=hg, away_goals=ag,
        source="synthetic-test", retrieved_at_utc=kickoff + timedelta(hours=1),
    )


def test_experiment_runs_candidates_on_same_validation_fixtures():
    history = [
        record("h1", 1, "A", "B", 2, 0),
        record("h2", 2, "B", "A", 0, 1),
        record("h3", 3, "A", "C", 1, 1),
        record("h4", 4, "C", "B", 2, 1),
    ]
    validation = [
        record("v1", 10, "A", "B", 2, 2),
        record("v2", 11, "B", "A", 0, 0),
        record("v3", 12, "A", "C", 3, 0),
    ]
    result = run_validation_experiment(
        history,
        validation,
        candidates={
            "poisson": {"model_name": "poisson"},
            "dc": {"model_name": "dixon_coles", "rho": -0.05},
            "hybrid": {
                "model_name": "hybrid", "rho": -0.05,
                "dixon_coles_weight": 0.5,
            },
        },
        market="over_2_5",
        probability_key="over_2_5",
    )
    assert result["validation_observations"] == 3
    assert result["selection_scope"] == "validation_only"
    assert result["final_test_evaluated"] is False
    assert result["selected_configuration"]["model_name"] in {
        "poisson", "dixon_coles", "hybrid"
    }
    assert result["validation_fixture_ids"] == ["v1", "v2", "v3"]


def test_experiment_rejects_unknown_configuration_keys():
    history = [record("h1", 1, "A", "B", 2, 0)]
    validation = [record("v1", 3, "A", "B", 1, 0)]
    try:
        run_validation_experiment(
            history, validation,
            candidates={"bad": {"model_name": "poisson", "test_set": []}},
            market="over_2_5", probability_key="over_2_5",
        )
    except ValueError as exc:
        assert "unsupported keys" in str(exc)
    else:
        raise AssertionError("unknown candidate configuration key was accepted")



def test_validation_experiment_passes_strict_availability_to_walk_forward():
    history = [record("h1", 1, "A", "B", 2, 0)]
    validation = [record("v1", 3, "A", "B", 1, 0)]
    ledger = [ResultAvailability(
        match_id="h1",
        version_id="v1",
        result_available_at_utc=BASE + timedelta(days=1, hours=2),
        retrieved_at_utc=BASE + timedelta(days=30),
        availability_method="archived_observation",
        evidence_ref="https://archive.example/h1/v1",
        provider="test-provider",
    )]
    result = run_validation_experiment(
        history,
        validation,
        candidates={"poisson": {"model_name": "poisson"}},
        market="over_2_5",
        probability_key="over_2_5",
        availability_ledger=ledger,
        require_result_availability=True,
    )
    assert result["validation_observations"] == 1
    assert result["selection_scope"] == "validation_only"

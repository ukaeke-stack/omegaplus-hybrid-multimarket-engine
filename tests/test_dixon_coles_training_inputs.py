from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.data.schema_v2 import CanonicalMatchV2
from omegaplus_engine.data.source_registry import DataSource
from omegaplus_engine.labels.dixon_coles_training_inputs import (
    build_governed_dixon_coles_training_inputs as _build_governed_dixon_coles_training_inputs,
)

UTC = timezone.utc
KICKOFF = datetime(2025, 1, 1, 15, tzinfo=UTC)
CUTOFF = datetime(2025, 2, 1, tzinfo=UTC)
DATASET_FP = "a" * 64
AUDIT_FP = "b" * 64
SOURCE = DataSource(source_id="provider", provider_name="Synthetic test provider",
                    source_type="public_dataset", enabled=True, training_approved=True)


def build_governed_dixon_coles_training_inputs(*args, **kwargs):
    kwargs.setdefault("source_registry", {SOURCE.source_id: SOURCE})
    return _build_governed_dixon_coles_training_inputs(*args, **kwargs)


def canonical(kickoff=KICKOFF):
    return CanonicalMatchV2(
        match_id="m1", competition_id="league", competition_name="League",
        country="Test", season="2024-25", round=None,
        match_date=kickoff.date(), kickoff_utc=kickoff,
        date_precision="timestamp", home_team="Home", away_team="Away",
        home_goals=2, away_goals=1, source="canonical",
        retrieved_at_utc=kickoff + timedelta(days=2),
        upstream_source="provider", upstream_source_url="https://example.test/match",
        upstream_licence="licence",
    )


def dataset():
    provenance = {
        key: [{
            "match_id": f"{key}-prior",
            "available_at_utc": "2024-12-01T10:00:00Z",
            "availability_evidence_ref": "reviewed-evidence",
            "source_id": "provider-a",
            "source_url": "https://example.test/prior",
            "licence_reference": "licence-ref",
        }]
        for key in ("home_team_at_home", "away_team_away")
    }
    return {
        "dataset_schema": "omegaplus-dixon-coles-scoreline-training-dataset-v1",
        "model_target": "dixon_coles_full_time_scoreline",
        "market_scope": "over_2_5",
        "dataset_fingerprint": DATASET_FP,
        "splits": {
            "train": [{
                "target_match_id": "m1",
                "target_kickoff_utc": "2025-01-01T15:00:00Z",
                "feature_version": "historical-pit-assembly-v1",
                "features": {
                    "home_team_at_home": {"matches": 4, "goals_for_avg": 2.0, "goals_against_avg": 1.0},
                    "away_team_away": {"matches": 3, "goals_for_avg": 1.0, "goals_against_avg": 2.0},
                },
                "feature_provenance": provenance,
                "label_provenance": {
                    "available_at_utc": "2025-01-01T19:00:00Z",
                    "availability_evidence_ref": "final-score-evidence",
                    "source_id": "provider",
                    "source_url": "https://example.test/match",
                    "licence_reference": "licence",
                },
                "target": {"home_goals": 2, "away_goals": 1},
            }],
            # This bridge must not read validation/test examples.
            "validation": [{"target_match_id": "future-validation-row"}],
            "test": [{"target_match_id": "future-test-row"}],
        },
    }


def readiness():
    return {
        "audit_schema": "omegaplus-dixon-coles-readiness-audit-v1",
        "dataset_fingerprint": DATASET_FP,
        "audit_fingerprint": AUDIT_FP,
        "readiness_status": "structurally_ready_for_governed_review",
        "blockers": [],
        "model_training_authorized": False,
        "model_evaluation_authorized": False,
        "production_ready": False,
    }


def test_bridges_only_train_split_to_point_in_time_rates():
    result = build_governed_dixon_coles_training_inputs(
        dataset(), readiness(), [canonical()], fit_cutoff_utc=CUTOFF, source_registry={SOURCE.source_id: SOURCE}
    )
    assert result.source_example_count == 1
    assert result.training_match_ids == ("m1",)
    assert result.row_sources == {"m1": SOURCE.source_id}
    assert len(result.observations) == 1
    assert result.observations[0].home_expected_goals == pytest.approx(2.0)
    assert result.observations[0].away_expected_goals == pytest.approx(1.0)
    assert result.observations[0].home_goals == 2
    assert result.observations[0].away_goals == 1
    assert result.market_scope == "over_2_5"
    assert result.training_authorized is False
    assert result.evaluation_authorized is False
    assert result.forecasting_authorized is False
    assert result.production_authorized is False


def test_rejects_readiness_audit_for_another_dataset():
    audit = readiness()
    audit["dataset_fingerprint"] = "c" * 64
    with pytest.raises(ValueError, match="different dataset"):
        build_governed_dixon_coles_training_inputs(
            dataset(), audit, [canonical()], fit_cutoff_utc=CUTOFF
        )


def test_rejects_blocked_readiness_audit():
    audit = readiness()
    audit["blockers"] = ["feature leakage"]
    with pytest.raises(ValueError, match="empty blockers"):
        build_governed_dixon_coles_training_inputs(
            dataset(), audit, [canonical()], fit_cutoff_utc=CUTOFF
        )


def test_rejects_non_ready_status():
    audit = readiness()
    audit["readiness_status"] = "blocked"
    with pytest.raises(ValueError, match="blocked"):
        build_governed_dixon_coles_training_inputs(
            dataset(), audit, [canonical()], fit_cutoff_utc=CUTOFF
        )


def test_rejects_future_train_target():
    data = dataset()
    data["splits"]["train"][0]["target_kickoff_utc"] = "2025-02-01T00:00:00Z"
    future_kickoff = datetime(2025, 2, 1, tzinfo=UTC)
    with pytest.raises(ValueError, match="fit cutoff"):
        build_governed_dixon_coles_training_inputs(
            data, readiness(), [canonical(kickoff=future_kickoff)], fit_cutoff_utc=CUTOFF
        )


def test_rejects_scoreline_or_provenance_mismatch():
    data = dataset()
    data["splits"]["train"][0]["target"]["home_goals"] = 4
    with pytest.raises(ValueError, match="scoreline conflicts"):
        build_governed_dixon_coles_training_inputs(
            data, readiness(), [canonical()], fit_cutoff_utc=CUTOFF
        )
    data = dataset()
    data["splits"]["train"][0]["label_provenance"]["licence_reference"] = "other"
    with pytest.raises(ValueError, match="label provenance"):
        build_governed_dixon_coles_training_inputs(
            data, readiness(), [canonical()], fit_cutoff_utc=CUTOFF
        )


def test_rejects_unrecognized_feature_version_and_missing_pit_provenance():
    data = dataset()
    data["splits"]["train"][0]["feature_version"] = "pit-v1"
    with pytest.raises(ValueError, match="unsupported feature_version"):
        build_governed_dixon_coles_training_inputs(
            data, readiness(), [canonical()], fit_cutoff_utc=CUTOFF
        )
    data = dataset()
    del data["splits"]["train"][0]["feature_provenance"]["home_team_at_home"]
    with pytest.raises(ValueError, match="lacks provenance"):
        build_governed_dixon_coles_training_inputs(
            data, readiness(), [canonical()], fit_cutoff_utc=CUTOFF
        )


def test_rejects_naive_fit_cutoff_and_duplicate_canonical_records():
    with pytest.raises(ValueError, match="timezone-aware"):
        build_governed_dixon_coles_training_inputs(
            dataset(), readiness(), [canonical()],
            fit_cutoff_utc=datetime(2025, 2, 1),
        )
    with pytest.raises(ValueError, match="duplicate canonical"):
        build_governed_dixon_coles_training_inputs(
            dataset(), readiness(), [canonical(), canonical()], fit_cutoff_utc=CUTOFF
        )


def test_rejects_source_without_training_approval():
    blocked = DataSource(source_id="provider", provider_name="Test provider", source_type="public_dataset", enabled=True, training_approved=False)
    with pytest.raises(PermissionError, match="not approved for model training"):
        build_governed_dixon_coles_training_inputs(dataset(), readiness(), [canonical()], fit_cutoff_utc=CUTOFF, source_registry={blocked.source_id: blocked})

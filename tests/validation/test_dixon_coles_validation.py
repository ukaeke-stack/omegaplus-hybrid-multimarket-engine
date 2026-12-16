from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.models.dixon_coles_fit import DixonColesRhoFit
from omegaplus_engine.models.dixon_coles_training import ChronologicalDixonColesFit
from omegaplus_engine.validation.dixon_coles_validation import evaluate_dixon_coles_validation

UTC = timezone.utc
CUTOFF = datetime(2025, 6, 1, tzinfo=UTC)


def fitted():
    rho_fit = DixonColesRhoFit(
        rho=-0.08, log_likelihood=-100.0, training_rows=120,
        fit_cutoff_utc=CUTOFF, rho_lower_bound=-0.5, rho_upper_bound=0.5,
        iterations=80, converged=True,
    )
    return ChronologicalDixonColesFit(
        fit=rho_fit, dataset_fingerprint="a" * 64,
        readiness_audit_fingerprint="b" * 64,
        first_training_kickoff_utc=datetime(2025, 1, 1, tzinfo=UTC),
        last_training_kickoff_utc=datetime(2025, 4, 30, tzinfo=UTC),
        training_fingerprint="d" * 64,
        training_authorized=True,
    )


def rows(count=120):
    return [
        {
            "match_id": f"v{i}",
            "kickoff_utc": CUTOFF + timedelta(days=i),
            "home_goals": 2 if i % 3 else 0,
            "away_goals": 1 if i % 4 else 0,
            "home_expected_goals": 1.45,
            "away_expected_goals": 1.15,
            "rate_provenance": {
                "availability_evidence_ref": f"evidence-{i}",
                "source_id": "licensed-source",
                "source_url": "https://example.com/source",
                "licence_reference": "test-licence",
                "available_at_utc": (CUTOFF + timedelta(days=i) - timedelta(hours=1)).isoformat(),
            },
        }
        for i in range(count)
    ]


def test_validation_scores_candidate_against_same_rate_rho_zero_baseline():
    result = evaluate_dixon_coles_validation(
        fitted(), rows(), training_match_ids=[f"t{i}" for i in range(120)],
        validation_dataset_fingerprint="c" * 64,
    )
    assert result["market_id"] == "over_2_5"
    assert result["sample_size"] == 120
    assert result["candidate"]["rho"] == -0.08
    assert result["baseline"]["rho"] == 0.0
    assert result["training_validation_overlap"] is False
    assert result["test_partition_accessed"] is False
    assert result["promotion_eligible"] is False
    assert result["evidence_fingerprint"].startswith("sha256:")


def test_rejects_training_validation_overlap():
    data = rows()
    data[0]["match_id"] = "train-1"
    with pytest.raises(ValueError, match="overlaps training IDs"):
        evaluate_dixon_coles_validation(
            fitted(), data, training_match_ids=["train-1"],
            validation_dataset_fingerprint="c" * 64,
        )


def test_rejects_validation_before_fit_cutoff():
    data = rows()
    data[0]["kickoff_utc"] = CUTOFF - timedelta(seconds=1)
    with pytest.raises(ValueError, match="not on/after fit cutoff"):
        evaluate_dixon_coles_validation(
            fitted(), data, training_match_ids=[],
            validation_dataset_fingerprint="c" * 64,
        )


def test_rejects_rate_provenance_available_at_or_after_kickoff():
    data = rows()
    data[0]["rate_provenance"]["available_at_utc"] = CUTOFF.isoformat()
    with pytest.raises(ValueError, match="not available before kickoff"):
        evaluate_dixon_coles_validation(
            fitted(), data, training_match_ids=[],
            validation_dataset_fingerprint="c" * 64,
        )


def test_rejects_small_sample_and_bad_fingerprint():
    with pytest.raises(ValueError, match="below minimum_sample_size"):
        evaluate_dixon_coles_validation(
            fitted(), rows(10), training_match_ids=[],
            validation_dataset_fingerprint="c" * 64,
        )
    with pytest.raises(ValueError, match="SHA-256"):
        evaluate_dixon_coles_validation(
            fitted(), rows(), training_match_ids=[],
            validation_dataset_fingerprint="not-a-fingerprint",
        )

import pytest

from omegaplus_engine.learning.over25_independent_benchmark import (
    evaluate_over25_independent_benchmark,
)


def rows():
    return [
        {
            "fixture_id": f"fixture-{index:03d}",
            "kickoff_at": f"2026-01-{(index // 24) + 1:02d}T{index % 24:02d}:00:00+00:00",
            "target_over_2_5": index % 2,
            "candidate_probability": 0.7 if index % 2 else 0.3,
            "benchmark_probability": 0.6 if index % 2 else 0.4,
            "settlement_source": "official_match_centre",
        }
        for index in range(120)
    ]


def evaluate(data):
    return evaluate_over25_independent_benchmark(
        data,
        benchmark_id="frozen-baseline",
        benchmark_version="1.2.0",
        benchmark_definition="Predeclared baseline probability model",
        benchmark_source="documented_internal_baseline",
        bootstrap_replicates=400,
        random_seed=42,
    )


def test_paired_benchmark_report_is_deterministic_and_diagnostic_only():
    first = evaluate(rows())
    second = evaluate(rows())
    assert first == second
    assert first["sample_size"] == 120
    assert first["candidate_brier_better"] is True
    assert first["candidate_minus_benchmark_brier_delta"] < 0
    assert first["status"] == "diagnostic_only"
    assert first["forecasting_authorized"] is False
    assert first["production_authorized"] is False
    assert first["holdout_custody_verified"] is False


def test_requires_exact_fixture_pairing_and_rejects_duplicates():
    data = rows()
    data[1]["fixture_id"] = data[0]["fixture_id"]
    with pytest.raises(ValueError, match="duplicate fixture_id"):
        evaluate(data)
    data = rows()
    data[0]["benchmark_probability"] = 1.0
    with pytest.raises(ValueError, match="strictly between zero and one"):
        evaluate(data)


def test_requires_strict_chronology_and_timezone_aware_timestamps():
    data = rows()
    data[1]["kickoff_at"] = data[0]["kickoff_at"]
    with pytest.raises(ValueError, match="strictly chronological"):
        evaluate(data)
    data = rows()
    data[0]["kickoff_at"] = "2026-01-01T00:00:00"
    with pytest.raises(ValueError, match="include a timezone"):
        evaluate(data)


def test_rejects_missing_provenance_small_sample_and_invalid_targets():
    with pytest.raises(ValueError, match="benchmark_source"):
        evaluate_over25_independent_benchmark(
            rows(), benchmark_id="baseline", benchmark_version="1",
            benchmark_definition="definition", benchmark_source=" ",
        )
    with pytest.raises(ValueError, match="below minimum_sample_size"):
        evaluate_over25_independent_benchmark(
            rows()[:20], benchmark_id="baseline", benchmark_version="1",
            benchmark_definition="definition", benchmark_source="source",
        )
    data = rows()
    data[0]["target_over_2_5"] = True
    with pytest.raises(ValueError, match="integer 0 or 1"):
        evaluate(data)


def test_rejects_single_class_and_invalid_bootstrap_configuration():
    data = rows()
    for row in data:
        row["target_over_2_5"] = 0
    with pytest.raises(ValueError, match="both target classes"):
        evaluate(data)
    with pytest.raises(ValueError, match="bootstrap_replicates"):
        evaluate_over25_independent_benchmark(
            rows(), benchmark_id="baseline", benchmark_version="1",
            benchmark_definition="definition", benchmark_source="source",
            bootstrap_replicates=100,
        )

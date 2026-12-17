import math

import pytest

from omegaplus_engine.learning.multiway_cluster_variance import (
    multiway_clustered_mean_variance,
)


def test_one_way_variance_matches_cluster_score_formula():
    values = [1.0, 2.0, 4.0, 5.0]
    labels = ["a", "a", "b", "b"]
    report = multiway_clustered_mean_variance(values, {"competition": labels})
    mean = sum(values) / len(values)
    expected = sum(
        (sum(value - mean for value, label in zip(values, labels) if label == group)) ** 2
        for group in {"a", "b"}
    ) / len(values) ** 2
    assert report["variance_estimate"] == pytest.approx(expected)
    assert report["standard_error"] == pytest.approx(math.sqrt(expected))


def test_two_way_variance_uses_inclusion_exclusion_intersections():
    values = [1.0, 2.0, 4.0, 8.0]
    first = ["a", "a", "b", "b"]
    second = ["x", "y", "x", "y"]
    report = multiway_clustered_mean_variance(
        values, {"team_group": first, "time_block": second}
    )
    mean = sum(values) / len(values)
    residuals = [value - mean for value in values]

    def score_sum(keys):
        buckets = {}
        for key, residual in zip(keys, residuals):
            buckets[key] = buckets.get(key, 0.0) + residual
        return sum(score * score for score in buckets.values())

    expected = (
        score_sum(first)
        + score_sum(second)
        - score_sum(list(zip(first, second)))
    ) / len(values) ** 2
    assert report["variance_estimate"] == pytest.approx(expected)
    assert len(report["components"]) == 3
    assert report["components"][-1]["sign"] == -1


def test_three_way_inclusion_exclusion_has_seven_components():
    report = multiway_clustered_mean_variance(
        [1, 3, 2, 5, 4, 7],
        {
            "home_team": ["a", "a", "b", "b", "c", "c"],
            "competition": ["x", "x", "x", "x", "y", "y"],
            "time": [1, 2, 1, 2, 1, 2],
        },
    )
    assert len(report["components"]) == 7
    assert report["components"][-1]["sign"] == 1
    assert report["research_only"] is True


@pytest.mark.parametrize("values, dimensions", [
    ([1], {"team": ["a"]}),
    ([1, float("nan")], {"team": ["a", "b"]}),
    ([1, 2], {}),
    ([1, 2], {"team": ["a"]}),
    ([1, 2], {"team": ["a", None]}),
    ([1, 2], {"team": ["a"]}),
    ([1, 2], {"team": [["a"], ["b"]]}),
])
def test_rejects_invalid_inputs(values, dimensions):
    with pytest.raises(ValueError):
        multiway_clustered_mean_variance(values, dimensions)


def test_negative_variance_is_not_silently_clipped():
    # This configuration can produce a negative inclusion-exclusion estimate.
    values = [0.0, 0.0, 0.0, 10.0]
    report = multiway_clustered_mean_variance(
        values,
        {
            "row_group": ["a", "a", "b", "b"],
            "column_group": ["x", "y", "x", "y"],
        },
    )
    assert report["variance_estimate_nonnegative"] == (report["variance_estimate"] >= 0)
    if report["variance_estimate"] < 0:
        assert report["standard_error"] is None



def test_inference_refuses_dimensions_below_minimum_cluster_count():
    from omegaplus_engine.learning.multiway_cluster_variance import (
        multiway_clustered_mean_inference,
    )

    report = multiway_clustered_mean_inference(
        list(range(20)),
        {"team": [f"t{i}" for i in range(20)]},
        minimum_clusters_per_dimension=30,
    )
    assert report["inference_available"] is False
    assert report["inference_status"] == "insufficient_clusters"
    assert report["confidence_interval"] is None


def test_inference_reports_asymptotic_interval_when_cluster_gate_passes():
    from omegaplus_engine.learning.multiway_cluster_variance import (
        multiway_clustered_mean_inference,
    )

    values = [float(i) for i in range(60)]
    labels = [f"cluster-{i}" for i in range(60)]
    report = multiway_clustered_mean_inference(
        values,
        {"team": labels, "time": labels},
        minimum_clusters_per_dimension=30,
    )
    assert report["inference_available"] is True
    assert report["inference_status"] == "asymptotic_interval_available"
    low, high = report["confidence_interval"]
    assert low < report["variance_report"]["mean"] < high
    assert 0 <= report["two_sided_p_value"] <= 1
    assert report["model_performance_evidence"] is False


@pytest.mark.parametrize("kwargs", [
    {"confidence_level": 1.0},
    {"confidence_level": 0.0},
    {"confidence_level": True},
    {"minimum_clusters_per_dimension": 1},
    {"minimum_clusters_per_dimension": True},
])
def test_inference_rejects_invalid_gate_parameters(kwargs):
    from omegaplus_engine.learning.multiway_cluster_variance import (
        multiway_clustered_mean_inference,
    )

    with pytest.raises(ValueError):
        multiway_clustered_mean_inference(
            [1.0, 2.0, 3.0],
            {"team": ["a", "b", "c"]},
            **kwargs,
        )

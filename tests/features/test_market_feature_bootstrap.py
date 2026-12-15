import copy
import pytest

from omegaplus_engine.features.market_feature_bootstrap import audit_market_feature_bootstrap


def _rows():
    rows = []
    for i in range(80):
        target = int(i >= 40)
        rows.append({
            "row_id": f"r{i}",
            "features": {
                "signal": float(i) + (0.2 if i % 3 else -0.1),
                "inverse_signal": float(-i),
                "noise": float((i * 17) % 23),
                "constant": 1.0,
            },
            "targets": {"over_2_5": target},
        })
    return rows


def test_bootstrap_is_reproducible_and_does_not_mutate_inputs():
    rows = _rows()
    before = copy.deepcopy(rows)
    first = audit_market_feature_bootstrap(rows, market_ids=["over_2_5"], n_resamples=30, random_seed=91)
    second = audit_market_feature_bootstrap(rows, market_ids=["over_2_5"], n_resamples=30, random_seed=91)
    assert first["report_fingerprint"] == second["report_fingerprint"]
    assert rows == before
    assert first["held_out_data_used"] is False


def test_selection_frequency_and_support_are_bounded():
    report = audit_market_feature_bootstrap(
        _rows(), market_ids=["over_2_5"], n_resamples=25, top_k=2
    )
    for feature in report["markets"][0]["features"]:
        assert 0 <= feature["top_k_selection_frequency"] <= 1
        assert 0 <= feature["association_support_rate"] <= 1
        assert feature["top_k_selection_count"] <= 25
    signal = next(item for item in report["markets"][0]["features"] if item["feature"] == "signal")
    assert signal["top_k_selection_frequency"] == 1.0


def test_stratified_draw_preserves_both_class_counts():
    report = audit_market_feature_bootstrap(
        _rows(), market_ids=["over_2_5"], n_resamples=8, sample_fraction=0.5
    )
    market = report["markets"][0]
    assert market["sampled_class_counts_per_resample"] == {"0": 20, "1": 20}
    assert all(item["sampled_class_counts"] == {"0": 20, "1": 20}
               for item in market["resample_diagnostics"])


def test_insufficient_original_class_support_is_rejected():
    rows = _rows()
    for row in rows:
        row["targets"]["over_2_5"] = 0
    with pytest.raises(ValueError, match="at least"):
        audit_market_feature_bootstrap(rows, market_ids=["over_2_5"], n_resamples=5)


@pytest.mark.parametrize("kwargs", [
    {"n_resamples": 1}, {"sample_fraction": 0}, {"sample_fraction": 1.1},
    {"random_seed": -1}, {"top_k": 0}, {"minimum_selection_frequency": 1.1},
    {"minimum_class_samples": 1}, {"minimum_feature_samples": 3},
])
def test_invalid_configuration_rejected(kwargs):
    with pytest.raises(ValueError):
        audit_market_feature_bootstrap(_rows(), market_ids=["over_2_5"], **kwargs)


def test_unknown_market_and_duplicate_market_ids_rejected():
    with pytest.raises(KeyError):
        audit_market_feature_bootstrap(_rows(), market_ids=["not_a_market"], n_resamples=5)
    with pytest.raises(ValueError, match="unique"):
        audit_market_feature_bootstrap(_rows(), market_ids=["over_2_5", "over_2_5"], n_resamples=5)


@pytest.mark.parametrize("sample_fraction", [0.01, 0.1, 0.24])
def test_sample_fraction_cannot_create_undersized_class_draws(sample_fraction):
    with pytest.raises(ValueError, match="below minimum_class_samples"):
        audit_market_feature_bootstrap(
            _rows(), market_ids=["over_2_5"], n_resamples=5,
            sample_fraction=sample_fraction, minimum_class_samples=5,
        )


def test_sample_fraction_at_minimum_valid_class_draw_is_accepted():
    report = audit_market_feature_bootstrap(
        _rows(), market_ids=["over_2_5"], n_resamples=5,
        sample_fraction=0.125, minimum_class_samples=5,
    )
    assert report["markets"][0]["sampled_class_counts_per_resample"] == {"0": 5, "1": 5}

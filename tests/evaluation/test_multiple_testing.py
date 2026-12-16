import pytest

from omegaplus_engine.evaluation.multiple_testing import holm_adjust_pvalues


def test_holm_adjustment_is_step_down_and_controls_family_decisions():
    result = holm_adjust_pvalues({
        "hypothesis-a": 0.01,
        "hypothesis-b": 0.04,
        "hypothesis-c": 0.03,
    }, family_alpha=0.05)
    assert result["ordered_hypothesis_ids"] == [
        "hypothesis-a", "hypothesis-c", "hypothesis-b"
    ]
    assert result["adjusted_p_values"] == {
        "hypothesis-a": pytest.approx(0.03),
        "hypothesis-c": pytest.approx(0.06),
        "hypothesis-b": pytest.approx(0.06),
    }
    assert result["reject_at_family_alpha"] == {
        "hypothesis-a": True,
        "hypothesis-c": False,
        "hypothesis-b": False,
    }
    assert result["champion_selected"] is False
    assert result["production_authorized"] is False


def test_holm_is_deterministic_for_tied_p_values():
    first = holm_adjust_pvalues({"z": 0.02, "a": 0.02})
    second = holm_adjust_pvalues({"a": 0.02, "z": 0.02})
    assert first == second


@pytest.mark.parametrize("values", [{}, [], None])
def test_rejects_empty_or_invalid_family(values):
    with pytest.raises(ValueError, match="non-empty mapping"):
        holm_adjust_pvalues(values)


@pytest.mark.parametrize("value", [-0.01, 1.01, float("nan"), float("inf"), True, "bad"])
def test_rejects_invalid_p_values(value):
    with pytest.raises(ValueError, match="p-value"):
        holm_adjust_pvalues({"candidate-a": value})


@pytest.mark.parametrize("alpha", [0, 1, -0.1, float("nan"), True])
def test_rejects_invalid_family_alpha(alpha):
    with pytest.raises(ValueError, match="family_alpha"):
        holm_adjust_pvalues({"candidate-a": 0.02}, family_alpha=alpha)


def test_all_p_values_equal_one_remain_one():
    result = holm_adjust_pvalues({"a": 1.0, "b": 1.0, "c": 1.0})
    assert set(result["adjusted_p_values"].values()) == {1.0}
    assert not any(result["reject_at_family_alpha"].values())

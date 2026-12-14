from omegaplus_engine.strategy.contracts import StrategyCandidate
from omegaplus_engine.strategy.generator import generate_candidates


def candidate():
    return StrategyCandidate(
        "over_2_5", "poisson_decay",
        {"half_life_days": 90, "prior_strength": 8},
        "git:parent", "Test candidate.",
    )


def test_generator_is_deterministic_and_returns_distinct_candidates():
    first = generate_candidates("over_2_5", "git:abc123", strategy_families=("poisson_decay",))
    second = generate_candidates("over_2_5", "git:abc123", strategy_families=("poisson_decay",))
    assert [item.candidate_id for item in first] == [item.candidate_id for item in second]
    assert len(first) == 15
    assert len({item.candidate_id for item in first}) == 15


def test_generator_records_parent_strategy():
    items = generate_candidates("over_2_5", "git:abc123", parent_strategy_id="champion-7",
                                strategy_families=("poisson_decay",),
                                parameter_overrides={"poisson_decay": {"half_life_days": (60,)}})
    assert items
    assert all(item.parent_strategy_id == "champion-7" for item in items)


def test_generator_rejects_unknown_family_or_parameter():
    import pytest

    with pytest.raises(ValueError, match="unsupported strategy families"):
        generate_candidates("over_2_5", "git:abc123", strategy_families=("neural_magic",))
    with pytest.raises(ValueError, match="unsupported parameter"):
        generate_candidates("over_2_5", "git:abc123", strategy_families=("poisson_decay",),
                            parameter_overrides={"poisson_decay": {"secret_knob": (1,)}})


def test_generator_rejects_invalid_values_and_budget_overflow():
    import pytest

    with pytest.raises(ValueError, match="invalid value"):
        generate_candidates("over_2_5", "git:abc123", strategy_families=("poisson_decay",),
                            parameter_overrides={"poisson_decay": {"half_life_days": (0,)}})
    with pytest.raises(ValueError, match="exceeds max_candidates"):
        generate_candidates("over_2_5", "git:abc123", max_candidates=2)



def test_generator_rejects_markets_without_an_evaluator_contract():
    import pytest

    with pytest.raises(ValueError, match="unsupported market_id"):
        generate_candidates("both_teams_to_score", "git:abc123")


def test_generator_excludes_unimplemented_blend_family():
    import pytest

    with pytest.raises(ValueError, match="unsupported strategy families"):
        generate_candidates("over_2_5", "git:abc123", strategy_families=("poisson_dc_blend",))


def test_generator_enforces_a_hard_candidate_ceiling():
    import pytest

    with pytest.raises(ValueError, match="max_candidates"):
        generate_candidates("over_2_5", "git:abc123", max_candidates=151)


def test_refinement_explores_only_robust_parent_neighbours_and_is_deterministic():
    from omegaplus_engine.strategy.generator import generate_refined_candidates

    parent = StrategyCandidate(
        "over_2_5", "poisson_decay",
        {"half_life_days": 90, "prior_strength": 8},
        "git:parent", "Previously evaluated parent.",
    )
    weak = StrategyCandidate(
        "over_2_5", "poisson_decay",
        {"half_life_days": 60, "prior_strength": 4},
        "git:parent", "Weak candidate.",
    )
    ranking = (
        {
            "rank": 1,
            "candidate_id": parent.candidate_id,
            "beats_benchmark_on_both_metrics_with_adjusted_intervals": True,
        },
        {
            "rank": 2,
            "candidate_id": weak.candidate_id,
            "beats_benchmark_on_both_metrics_with_adjusted_intervals": False,
        },
    )
    first = generate_refined_candidates((parent, weak), ranking, "git:next")
    second = generate_refined_candidates((parent, weak), ranking, "git:next")
    assert len(first) == 6
    assert [item.candidate_id for item in first] == [item.candidate_id for item in second]
    assert all(item.parent_strategy_id == parent.candidate_id for item in first)
    assert all(item.candidate_id != weak.candidate_id for item in first)
    assert all(item.code_version == "git:next" for item in first)


def test_refinement_returns_empty_when_no_parent_passes_adjusted_intervals():
    from omegaplus_engine.strategy.generator import generate_refined_candidates

    parent = candidate()
    result = generate_refined_candidates(
        (parent,),
        ({
            "rank": 1,
            "candidate_id": parent.candidate_id,
            "beats_benchmark_on_both_metrics_with_adjusted_intervals": False,
        },),
        "git:next",
    )
    assert result == ()


def test_refinement_rejects_unverified_or_out_of_cohort_ranking_rows():
    import pytest
    from omegaplus_engine.strategy.generator import generate_refined_candidates

    parent = candidate()
    with pytest.raises(ValueError, match="explicit robust interval"):
        generate_refined_candidates(
            (parent,),
            ({"rank": 1, "candidate_id": parent.candidate_id},),
            "git:next",
        )
    with pytest.raises(ValueError, match="outside parent_candidates"):
        generate_refined_candidates(
            (parent,),
            ({
                "rank": 1,
                "candidate_id": "unknown-candidate",
                "beats_benchmark_on_both_metrics_with_adjusted_intervals": True,
            },),
            "git:next",
        )


def test_refinement_rejects_budget_overflow_instead_of_silent_truncation():
    import pytest
    from omegaplus_engine.strategy.generator import generate_refined_candidates

    parent = candidate()
    with pytest.raises(ValueError, match="exceeds max_candidates"):
        generate_refined_candidates(
            (parent,),
            ({
                "rank": 1,
                "candidate_id": parent.candidate_id,
                "beats_benchmark_on_both_metrics_with_adjusted_intervals": True,
            },),
            "git:next",
            max_candidates=5,
        )

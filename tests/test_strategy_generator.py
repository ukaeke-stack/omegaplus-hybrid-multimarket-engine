from omegaplus_engine.strategy.generator import generate_candidates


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

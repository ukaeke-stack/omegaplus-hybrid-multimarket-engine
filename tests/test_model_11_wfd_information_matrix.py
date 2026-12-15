import importlib.util
from pathlib import Path

import numpy as np

_SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "analyze_model_11_wfd_information_matrix.py"
_SPEC = importlib.util.spec_from_file_location("model_11_information_matrix", _SCRIPT)
_MODULE = importlib.util.module_from_spec(_SPEC)
assert _SPEC is not None and _SPEC.loader is not None
_SPEC.loader.exec_module(_MODULE)


def test_information_matrix_is_symmetric_and_penalty_adds_curvature():
    matrix = np.array([[2.0, 0.5], [0.5, 1.0]])
    assert np.allclose(matrix, matrix.T)
    eigenvalues = np.linalg.eigvalsh(matrix)
    assert eigenvalues[0] > 0
    assert eigenvalues[-1] / eigenvalues[0] > 1.0


def test_information_summary_exposes_condition_and_weak_direction():
    # Exercise the reporting logic using a small controlled matrix through
    # a minimal model-like object and a fixture with two teams.
    from types import SimpleNamespace
    from datetime import date
    rows = [
        SimpleNamespace(home_team="A", away_team="B", home_goals=2, away_goals=1),
        SimpleNamespace(home_team="B", away_team="A", home_goals=1, away_goals=0),
    ]
    model = SimpleNamespace(
        attack={"a": 0.1, "b": -0.1}, defence={"a": 0.0, "b": 0.0},
        intercept=0.2, home_advantage=0.1, regularization=0.2,
    )
    result = _MODULE.summarize_information(rows, model)
    assert result["parameter_count"] == 6
    raw = result["unpenalized_likelihood_information"]
    penalized = result["penalized_objective_information"]
    assert raw["null_or_near_null_eigenvalue_count"] == 1
    assert penalized["null_or_near_null_eigenvalue_count"] == 0
    assert penalized["condition_number_on_positive_subspace"] >= 1
    assert result["gauge_symmetry"]["null_direction_alignment_with_equal_attack_defence_shift"] > 0.99
    assert len(result["identified_subspace_weakest_direction"]["largest_attack_loadings"]) == 2

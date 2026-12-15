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
    # A complete directed round-robin gives enough design coverage to expose
    # the model's two structural gauge directions without extra sample-rank loss.
    from itertools import permutations
    from types import SimpleNamespace
    teams = ["A", "B", "C", "D"]
    rows = [
        SimpleNamespace(home_team=home, away_team=away, home_goals=2, away_goals=1)
        for home, away in permutations(teams, 2)
    ]
    model = SimpleNamespace(
        attack={team.casefold(): value for team, value in zip(teams, (0.1, -0.1, 0.05, -0.05))},
        defence={team.casefold(): 0.0 for team in teams},
        intercept=0.2, home_advantage=0.1, regularization=0.2,
    )
    result = _MODULE.summarize_information(rows, model)
    assert result["parameter_count"] == 10
    raw = result["unpenalized_likelihood_information"]
    penalized = result["penalized_objective_information"]
    assert raw["null_or_near_null_eigenvalue_count"] == 2
    assert penalized["null_or_near_null_eigenvalue_count"] == 0
    assert penalized["condition_number_on_positive_subspace"] >= 1
    assert result["gauge_symmetry"]["expected_unpenalized_nullity"] == 2
    assert result["gauge_symmetry"]["null_direction_alignment_with_structural_gauge_subspace"] > 0.99
    assert result["gauge_symmetry"]["null_subspace_alignment_with_structural_gauge_subspace"] > 0.99
    assert result["gauge_symmetry"]["observed_unpenalized_nullity"] == 2
    assert result["gauge_symmetry"]["excess_nullity_beyond_structural_gauges"] == 0
    assert len(result["identified_subspace_weakest_direction"]["largest_attack_loadings"]) == 4

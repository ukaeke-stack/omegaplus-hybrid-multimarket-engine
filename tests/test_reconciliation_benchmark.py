import importlib.util
from pathlib import Path


_SCRIPT = (
    Path(__file__).resolve().parents[1]
    / "scripts"
    / "benchmark_reconciliation.py"
)
_SPEC = importlib.util.spec_from_file_location("benchmark_reconciliation", _SCRIPT)
assert _SPEC is not None and _SPEC.loader is not None
_MODULE = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_MODULE)
run = _MODULE.run


def test_synthetic_reconciliation_benchmark_checks_reference_outcomes():
    report = run(size=12, repeats=1)
    assert report["synthetic_only"] is True
    scenarios = report["scenarios"]
    assert [scenario["name"] for scenario in scenarios] == [
        "sparse", "medium", "dense"
    ]
    assert scenarios[0]["matched_pairs"] == 12
    assert scenarios[0]["ambiguous_left"] == 0
    assert scenarios[0]["ambiguous_right"] == 0
    assert scenarios[2]["matched_pairs"] == 0
    assert scenarios[2]["ambiguous_left"] == 12
    assert scenarios[2]["ambiguous_right"] == 12
    for scenario in scenarios:
        assert scenario["indexed_production"]["median_seconds"] >= 0
        assert scenario["brute_force_reference"]["median_seconds"] >= 0

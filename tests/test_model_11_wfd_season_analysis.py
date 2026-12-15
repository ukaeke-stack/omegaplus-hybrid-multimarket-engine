from datetime import date
import importlib.util
from pathlib import Path

from omegaplus_engine.data.adapters_wfd import WorldFootballDatabaseRecord

_SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "analyze_model_11_wfd_season_aware.py"
_SPEC = importlib.util.spec_from_file_location("model_11_season_analysis_script", _SCRIPT)
_MODULE = importlib.util.module_from_spec(_SPEC)
assert _SPEC is not None and _SPEC.loader is not None
_SPEC.loader.exec_module(_MODULE)
analyze = _MODULE.analyze


def _records(count=40):
    teams = ["A", "B", "C", "D"]
    result = []
    for index in range(count):
        home, away = teams[index % 4], teams[(index + 1) % 4]
        result.append(WorldFootballDatabaseRecord(
            match_id=f"analysis-{index}", competition_id="league-1",
            competition_name="League One", country="Testland", season="2020/21",
            round=None, match_date=date(2020, 8, 1), kickoff_utc=None,
            date_precision="date", home_team=home, away_team=away,
            home_goals=2 if home in {"A", "B"} else 1,
            away_goals=1 if away in {"A", "B"} else 0,
            upstream_source="source-x", upstream_source_url="https://example.test/source",
            upstream_licence="CC0-1.0", source_row_number=index + 2,
        ))
    return result


def test_analysis_reports_season_fit_without_authorizing_predictions():
    report = analyze(
        _records(), source_release_sha256="a" * 64,
        canonical_snapshot_sha256="b" * 64,
        approved_training_licences=["CC0-1.0"],
    )
    assert report["summary"]["competitions_with_pooled_fit"] == 1
    assert report["summary"]["season_groups_fitted"] == 1
    assert report["summary"]["season_training_rows"] == 40
    diagnostics = report["season_groups"][0]["team_effect_delta_diagnostics"]
    assert diagnostics["active_teams"] == 4
    assert diagnostics["active_team_attack_rank_correlation_vs_pooled"] is not None
    assert diagnostics["active_team_defence_rank_correlation_vs_pooled"] is not None
    assert report["analysis_schema"] == "model-11-wfd-season-aware-analysis-v4"
    assert report["scientific_status"]["strict_wfd_benchmark_eligible_records"] == 0
    assert report["scientific_status"]["chronological_validation_performed"] is False
    assert report["scientific_status"]["forecasting_authorized"] is False
    assert report["scientific_status"]["production_authorized"] is False


def test_summary_includes_active_team_rank_stability_distributions():
    report = analyze(
        _records(), source_release_sha256="a" * 64,
        canonical_snapshot_sha256="b" * 64,
        approved_training_licences=["CC0-1.0"],
    )
    summary = report["summary"]
    for key in (
        "active_team_attack_rank_correlation_vs_pooled",
        "active_team_defence_rank_correlation_vs_pooled",
    ):
        assert summary[key]["min"] is not None
        assert summary[key]["median"] is not None
        assert summary[key]["max"] is not None
    assert "active_team_rank_correlation_scope" in summary


def test_split_sample_stability_is_deterministic_and_research_only():
    kwargs = {
        "source_release_sha256": "a" * 64,
        "canonical_snapshot_sha256": "b" * 64,
        "approved_training_licences": ["CC0-1.0"],
        "split_sample_diagnostics": True,
    }
    first = analyze(_records(120), **kwargs)
    second = analyze(_records(120), **kwargs)
    assert first["summary"]["split_sample_diagnostics_enabled"] is True
    assert first["summary"]["split_sample_seeds"] == [17, 37, 73]
    assert first["summary"]["split_sample_comparisons"] == 3
    assert first["summary"]["split_sample_skipped"] == 0
    assert first["summary"]["split_sample_attack_rank_correlation_between_halves"] == second["summary"]["split_sample_attack_rank_correlation_between_halves"]
    for item in first["season_groups"][0]["split_sample_stability"]:
        assert item["status"] == "fitted"
        assert item["chronology_used"] is False
        assert item["benchmark_eligible"] is False
        assert item["forecasting_authorized"] is False
        assert item["production_authorized"] is False

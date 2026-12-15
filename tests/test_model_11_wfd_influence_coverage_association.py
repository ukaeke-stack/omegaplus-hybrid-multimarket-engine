import pytest
import importlib.util
from pathlib import Path

_SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "analyze_model_11_wfd_influence_coverage_association.py"
_SPEC = importlib.util.spec_from_file_location("model_11_influence_coverage_association", _SCRIPT)
_MODULE = importlib.util.module_from_spec(_SPEC)
assert _SPEC is not None and _SPEC.loader is not None
_SPEC.loader.exec_module(_MODULE)


def test_joins_omitted_team_to_observed_fixture_exposure():
    influence = {
        "analysis_schema": "influence-v1",
        "season_results": [{
            "competition_id": "league-x", "season": "2025",
            "regularization_results": [{
                "regularization": 0.05, "status": "fitted",
                "team_omissions": [{
                    "omitted_team": "Team A", "status": "fitted",
                    "attack_log_effect_mae_vs_full": 0.03,
                    "defence_log_effect_mae_vs_full": 0.02,
                    "attack_rank_correlation_vs_full": 0.9,
                    "defence_rank_correlation_vs_full": 0.95,
                }],
            }],
        }],
    }
    coverage = {
        "analysis_schema": "coverage-v1",
        "season_results": [{
            "competition_id": "league-x", "season": "2025",
            "teams": [{
                "team": "team a", "total_fixtures": 20, "home_fixtures": 10,
                "away_fixtures": 10, "home_away_count_gap": 0,
            }],
        }],
    }
    report = _MODULE.build_report(influence, coverage)
    assert report["joined_omission_count"] == 1
    assert report["joined_omissions"][0]["total_fixtures"] == 20
    assert report["scientific_status"]["strict_wfd_benchmark_eligible_records"] == 0
    assert report["scientific_status"]["production_authorized"] is False


def test_missing_coverage_is_not_fabricated():
    report = _MODULE.build_report(
        {"season_results": [{"competition_id": "x", "season": "1",
          "regularization_results": [{"regularization": 0.05, "status": "fitted",
          "team_omissions": [{"omitted_team": "A", "status": "fitted"}]}]}]},
        {"season_results": []},
    )
    assert report["joined_omission_count"] == 0


def test_within_season_centering_removes_season_level_offsets():
    rows = []
    for season, offset in (("s1", 0.0), ("s2", 100.0)):
        for exposure, sensitivity in ((10, 1.0), (20, 2.0), (30, 3.0), (40, 4.0)):
            rows.append({
                "competition_id": "league", "season": season,
                "total_fixtures": exposure, "sensitivity": sensitivity + offset,
            })
    result = _MODULE._within_season_centered(rows, "total_fixtures", "sensitivity")
    assert result["included_seasons"] == 2
    assert result["pearson"]["coefficient"] == pytest.approx(1.0)
    assert result["pearson"]["n"] == 8


def test_season_stratified_associations_keep_seasons_separate():
    rows = []
    for season, values in (
        ("s1", ((10, 1), (20, 2), (30, 3))),
        ("s2", ((10, 3), (20, 2), (30, 1))),
    ):
        for exposure, sensitivity in values:
            rows.append({
                "competition_id": "league", "season": season,
                "total_fixtures": exposure, "sensitivity": sensitivity,
            })
    result = _MODULE._season_stratified(rows, "total_fixtures", "sensitivity")
    assert [row["season"] for row in result] == ["s1", "s2"]
    assert result[0]["pearson"]["coefficient"] == pytest.approx(1.0)
    assert result[1]["pearson"]["coefficient"] == pytest.approx(-1.0)
    assert all(row["pearson"]["n"] == 3 for row in result)


def test_season_stratified_association_marks_constant_exposure_insufficient():
    rows = [
        {"competition_id": "league", "season": "s1",
         "total_fixtures": 10, "sensitivity": value}
        for value in (1, 2, 3)
    ]
    result = _MODULE._season_stratified(rows, "total_fixtures", "sensitivity")
    assert result[0]["pearson"]["coefficient"] is None
    assert result[0]["pearson"]["status"] == "insufficient_variation_or_sample"


def test_season_diagnostics_summarize_coverage_and_omission_stability():
    influence = {
        "season_results": [{
            "competition_id": "league", "season": "2025",
            "regularization_results": [{
                "regularization": 0.05, "status": "fitted",
                "team_omissions": [
                    {"omitted_team": "A", "status": "fitted",
                     "attack_log_effect_mae_vs_full": 0.1},
                    {"omitted_team": "B", "status": "fitted",
                     "attack_log_effect_mae_vs_full": 0.3},
                ],
            }],
        }],
    }
    coverage = {
        "season_results": [{
            "competition_id": "league", "season": "2025",
            "teams": [
                {"team": "A", "total_fixtures": 8, "home_away_count_gap": 2},
                {"team": "B", "total_fixtures": 10, "home_away_count_gap": 0},
                {"team": "C", "total_fixtures": 10, "home_away_count_gap": 2},
            ],
        }],
    }
    result = _MODULE._season_diagnostics(influence, coverage)[0]
    assert result["team_count"] == 3
    assert result["fixture_exposure"] == {
        "minimum": 8, "maximum": 10, "unique_team_counts": 2,
    }
    assert result["home_away_imbalance_fraction"]["median"] == pytest.approx(0.2)
    fit = result["regularization_results"][0]
    assert fit["metrics"]["attack_log_effect_mae_vs_full"]["median"] == pytest.approx(0.2)
    assert fit["metrics"]["attack_log_effect_mae_vs_full"]["p90"] == pytest.approx(0.3)
    assert fit["metrics"]["attack_log_effect_mae_vs_full"]["n"] == 2


def test_season_diagnostics_reports_missing_coverage_without_inventing_values():
    result = _MODULE._season_diagnostics(
        {"season_results": [{
            "competition_id": "league", "season": "2025",
            "regularization_results": [],
        }]},
        {"season_results": []},
    )[0]
    assert result["team_count"] == 0
    assert result["fixture_exposure"]["minimum"] is None
    assert result["home_away_imbalance_fraction"]["median"] is None


def test_report_records_exact_input_sha256_provenance():
    report = _MODULE.build_report(
        {"analysis_schema": "influence-v1", "season_results": []},
        {"analysis_schema": "coverage-v1", "season_results": []},
        influence_report_sha256="a" * 64,
        fixture_coverage_report_sha256="b" * 64,
    )
    assert report["source"]["influence_report_sha256"] == "a" * 64
    assert report["source"]["fixture_coverage_report_sha256"] == "b" * 64
    assert report["source"]["digest_algorithm"] == "sha256"


def test_expected_input_digest_mismatch_is_rejected():
    with pytest.raises(ValueError, match="SHA256 mismatch"):
        _MODULE.verify_expected_sha256("a" * 64, "b" * 64, "influence report")


def test_sha256_file_hashes_exact_bytes(tmp_path):
    path = tmp_path / "input.json"
    path.write_bytes(b'{"stable": true}\\n')
    import hashlib
    expected = hashlib.sha256(b'{"stable": true}\\n').hexdigest()
    assert _MODULE.sha256_file(path) == expected

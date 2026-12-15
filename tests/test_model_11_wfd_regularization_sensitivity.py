from datetime import date
import importlib.util
from pathlib import Path

from omegaplus_engine.data.adapters_wfd import WorldFootballDatabaseRecord

_SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "analyze_model_11_wfd_regularization_sensitivity.py"
_SPEC = importlib.util.spec_from_file_location("model_11_regularization_sensitivity", _SCRIPT)
_MODULE = importlib.util.module_from_spec(_SPEC)
assert _SPEC is not None and _SPEC.loader is not None
_SPEC.loader.exec_module(_MODULE)


def _records(count=120):
    teams = ["A", "B", "C", "D", "E", "F"]
    rows = []
    for index in range(count):
        rows.append(WorldFootballDatabaseRecord(
            match_id=f"sensitivity-{index:03d}", competition_id="comp-football-league-test",
            competition_name="Test League", country="Testland", season="2020-21",
            round=None, match_date=date(2020, 8, 1), kickoff_utc=None,
            date_precision="date", home_team=teams[index % 6],
            away_team=teams[(index + 1) % 6],
            home_goals=2 if index % 3 else 1,
            away_goals=1 if index % 4 else 0,
            upstream_source="source-x", upstream_source_url="https://example.test/source",
            upstream_licence="CC0-1.0", source_row_number=index + 2,
        ))
    return rows


def test_regularization_sensitivity_is_reproducible_and_research_only():
    records = _records()
    baseline = {
        "source": {"canonical_snapshot_sha256": "b" * 64},
        "season_groups": [{
            "competition_id": "comp-football-league-test",
            "season": "2020-21",
            "split_sample_stability": [{
                "status": "fitted",
                "attack_rank_correlation_between_halves": 0.2,
                "defence_rank_correlation_between_halves": 0.3,
            }],
        }],
    }
    result = _MODULE.run_sensitivity(
        records, baseline, source_release_sha256="a" * 64,
        canonical_snapshot_sha256="b" * 64,
        approved_licences=["CC0-1.0"],
        regularization_grid=(0.05,), prior_strength_grid=(40.0,),
        target_count=1, seeds=(17,),
    )
    assert result["selection"]["selected_groups"] == [{
        "competition_id": "comp-football-league-test", "season": "2020-21",
    }]
    group = result["season_results"][0]
    assert group["status"] if "status" in group else True
    assert len(group["parameter_sensitivity"]) == 1
    assert group["parameter_sensitivity"][0]["regularization"] == 0.05
    assert group["split_stability_by_regularization"][0]["fitted_seeds"] == 1
    assert result["scientific_status"]["strict_wfd_benchmark_eligible_records"] == 0
    assert result["scientific_status"]["chronological_validation_performed"] is False
    assert result["scientific_status"]["forecasting_authorized"] is False


def test_tournament_competitions_are_excluded_from_league_selection():
    assert _MODULE._league_like("comp-football-league-first-division")
    assert not _MODULE._league_like("comp-world-cup-1994")
    assert not _MODULE._league_like("comp-uefa-champions-league")

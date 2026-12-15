from datetime import date
import importlib.util
from pathlib import Path

from omegaplus_engine.data.adapters_wfd import WorldFootballDatabaseRecord

_SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "analyze_model_11_wfd_team_influence.py"
_SPEC = importlib.util.spec_from_file_location("model_11_team_influence", _SCRIPT)
_MODULE = importlib.util.module_from_spec(_SPEC)
assert _SPEC is not None and _SPEC.loader is not None
_SPEC.loader.exec_module(_MODULE)


def _rows():
    teams = ["A", "B", "C", "D", "E", "F"]
    return [WorldFootballDatabaseRecord(
        match_id=f"loto-{i}", competition_id="comp-football-league-test",
        competition_name="Test League", country="Testland", season="2020-21",
        round=None, match_date=date(2020, 8, 1), kickoff_utc=None, date_precision="date",
        home_team=teams[i % 6], away_team=teams[(i + 1) % 6],
        home_goals=2 if i % 3 else 1, away_goals=1 if i % 4 else 0,
        upstream_source="source-x", upstream_source_url="https://example.test/source",
        upstream_licence="CC0-1.0", source_row_number=i + 2,
    ) for i in range(120)]


def test_team_omission_removes_every_fixture_involving_team():
    rows = _rows()
    reduced = _MODULE._without_team(rows, "a")
    assert len(reduced) < len(rows)
    assert all(r.home_team.casefold() != "a" and r.away_team.casefold() != "a" for r in reduced)
    assert len(_MODULE._teams(reduced)) == 5


def test_influence_report_is_explicitly_research_only():
    baseline = {"source": {"canonical_snapshot_sha256": "b" * 64}, "season_groups": [{
        "competition_id": "comp-football-league-test", "season": "2020-21",
        "split_sample_stability": [{"status": "fitted",
          "attack_rank_correlation_between_halves": 0.1,
          "defence_rank_correlation_between_halves": 0.2}],
    }]}
    report = _MODULE.run_influence_analysis(_rows(), baseline,
        source_release_sha256="a" * 64, canonical_snapshot_sha256="b" * 64,
        approved_licences=["CC0-1.0"], target_count=1, regularizations=(0.05,))
    assert len(report["season_results"]) == 1
    assert report["season_results"][0]["regularization_results"][0]["status"] == "fitted"
    assert report["scientific_status"]["strict_wfd_benchmark_eligible_records"] == 0
    assert report["scientific_status"]["chronological_validation_performed"] is False
    assert report["scientific_status"]["production_authorized"] is False

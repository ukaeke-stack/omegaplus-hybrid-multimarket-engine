from datetime import date
import importlib.util
from pathlib import Path

from omegaplus_engine.data.adapters_wfd import WorldFootballDatabaseRecord

_SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "analyze_model_11_wfd_stratified_split.py"
_SPEC = importlib.util.spec_from_file_location("model_11_stratified_split", _SCRIPT)
_MODULE = importlib.util.module_from_spec(_SPEC)
assert _SPEC is not None and _SPEC.loader is not None
_SPEC.loader.exec_module(_MODULE)


def _records(count=120):
    teams = ["A", "B", "C", "D", "E", "F"]
    rows = []
    for index in range(count):
        home = teams[index % len(teams)]
        away = teams[(index * 2 + 1) % len(teams)]
        if home == away:
            away = teams[(index + 1) % len(teams)]
        rows.append(WorldFootballDatabaseRecord(
            match_id=f"stratified-{index:03d}", competition_id="league-1",
            competition_name="League One", country="Testland", season="2020/21",
            round=None, match_date=date(2020, 8, 1), kickoff_utc=None,
            date_precision="date", home_team=home, away_team=away,
            home_goals=2 if index % 3 else 1, away_goals=1 if index % 4 else 0,
            upstream_source="source-x", upstream_source_url="https://example.test/source",
            upstream_licence="CC0-1.0", source_row_number=index + 2,
        ))
    return rows


def test_stratified_allocator_is_deterministic_and_balances_team_venue_coverage():
    rows = _records()
    first, coverage = _MODULE._stratified_halves(rows, 17)
    second, second_coverage = _MODULE._stratified_halves(rows, 17)
    assert [[r.match_id for r in half] for half in first] == [
        [r.match_id for r in half] for half in second
    ]
    assert coverage == second_coverage
    assert len(first[0]) + len(first[1]) == len(rows)
    assert set(r.match_id for r in first[0]).isdisjoint(
        set(r.match_id for r in first[1])
    )
    assert all(item["represented_in_both_halves"] for item in coverage.values())


def test_stratified_split_diagnostics_report_coverage_and_research_only_flags():
    rows = _records()
    result = _MODULE.stratified_split_sample_stability(
        rows, source_release_sha256="a" * 64,
        canonical_snapshot_sha256="b" * 64,
        approved_training_licences=["CC0-1.0"], regularization=0.05,
        seeds=(17,),
    )[0]
    assert result["status"] == "fitted"
    assert result["teams_in_both_halves"] == result["total_teams"] == 6
    assert result["missing_team_halves"] == []
    assert result["missing_team_venue_strata"] == []
    assert all(
        item["represented_in_both_halves"]
        for item in result["team_venue_coverage"].values()
    )
    assert result["chronology_used"] is False
    assert result["benchmark_eligible"] is False
    assert result["forecasting_authorized"] is False
    assert result["production_authorized"] is False

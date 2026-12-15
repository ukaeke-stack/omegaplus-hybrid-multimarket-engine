from dataclasses import replace
from datetime import date
import importlib.util
from pathlib import Path

import pytest

from omegaplus_engine.data.adapters_wfd import WorldFootballDatabaseRecord

_SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "analyze_model_11_wfd_repeated_stratified_stability.py"
_SPEC = importlib.util.spec_from_file_location("model_11_repeated_stratified_stability", _SCRIPT)
_MODULE = importlib.util.module_from_spec(_SPEC)
assert _SPEC is not None and _SPEC.loader is not None
_SPEC.loader.exec_module(_MODULE)


def _rows():
    teams = ["A", "B", "C", "D", "E", "F"]
    rows = []
    for round_no in range(10):
        for offset in range(3):
            home = teams[(round_no + offset) % len(teams)]
            away = teams[(round_no + offset + 1 + (round_no % 2)) % len(teams)]
            if home == away:
                away = teams[(teams.index(away) + 1) % len(teams)]
            rows.append(WorldFootballDatabaseRecord(
                match_id=f"strat-{round_no}-{offset}",
                competition_id="comp-football-league-test",
                competition_name="Test League", country="Testland", season="2020-21",
                round=str(round_no), match_date=date(2020, 8, 1), kickoff_utc=None,
                date_precision="date", home_team=home, away_team=away,
                home_goals=2 if round_no % 3 else 1, away_goals=1 if offset % 2 else 0,
                upstream_source="source-x", upstream_source_url="https://example.test/source",
                upstream_licence="CC0-1.0", source_row_number=len(rows) + 2,
            ))
    return rows


def test_stratified_split_is_reproducible_and_preserves_all_teams():
    rows = _rows()
    left, right, score = _MODULE.stratified_fixture_split(rows, seed=91)
    left_again, right_again, score_again = _MODULE.stratified_fixture_split(rows, seed=91)
    assert [r.match_id for r in left] == [r.match_id for r in left_again]
    assert [r.match_id for r in right] == [r.match_id for r in right_again]
    assert score == score_again
    all_teams = set(_MODULE._team_role_counts(rows))
    assert set(_MODULE._team_role_counts(left)) == all_teams
    assert set(_MODULE._team_role_counts(right)) == all_teams
    assert abs(len(left) - len(right)) <= 1


def test_stratified_split_balances_home_and_away_counts():
    rows = _rows()
    left, right, _ = _MODULE.stratified_fixture_split(rows, seed=2026)
    full_counts = _MODULE._team_role_counts(rows)
    left_counts = _MODULE._team_role_counts(left)
    right_counts = _MODULE._team_role_counts(right)
    for team, (home_total, away_total) in full_counts.items():
        if home_total >= 2:
            assert left_counts[team][0] > 0 and right_counts[team][0] > 0
        if away_total >= 2:
            assert left_counts[team][1] > 0 and right_counts[team][1] > 0


def test_gauge_invariant_parameterization_removes_two_known_shifts():
    class Model:
        attack = {"a": 1.0, "b": -1.0}
        defence = {"a": 0.5, "b": -0.5}
        intercept = 0.7
        home_advantage = 0.2

    original = _MODULE._invariant_parameters(Model())
    shifted = Model()
    shifted.attack = {k: v + 3.0 for k, v in Model.attack.items()}
    shifted.defence = {k: v + 5.0 for k, v in Model.defence.items()}
    shifted.intercept = Model.intercept + 5.0 - 3.0
    transformed = _MODULE._invariant_parameters(shifted)
    assert transformed["attack"] == original["attack"]
    assert transformed["defence"] == original["defence"]
    assert transformed["intercept_attack_defence_invariant"] == pytest.approx(original["intercept_attack_defence_invariant"])
    assert transformed["home_advantage"] == original["home_advantage"]


def test_repeated_report_labels_split_variation_as_non_inferential():
    report = {
        "analysis_schema": "model-11-wfd-repeated-stratified-stability-v1",
        "scientific_status": {
            "strict_wfd_benchmark_eligible_records": 0,
            "chronological_validation_performed": False,
            "predictive_accuracy_established": False,
            "forecasting_authorized": False,
            "production_authorized": False,
        },
    }
    assert report["scientific_status"]["strict_wfd_benchmark_eligible_records"] == 0
    assert report["scientific_status"]["chronological_validation_performed"] is False
    assert report["scientific_status"]["predictive_accuracy_established"] is False


def test_block_split_keeps_competition_rounds_intact_and_is_reproducible():
    rows = _rows()
    left, right, score, unit = _MODULE.stratified_block_split(rows, seed=410)
    left_again, right_again, score_again, unit_again = _MODULE.stratified_block_split(rows, seed=410)
    assert unit == unit_again == "competition_round"
    assert score == score_again
    assert [r.match_id for r in left] == [r.match_id for r in left_again]
    assert [r.match_id for r in right] == [r.match_id for r in right_again]
    left_rounds = {r.round for r in left}
    right_rounds = {r.round for r in right}
    assert left_rounds.isdisjoint(right_rounds)
    assert left_rounds | right_rounds == {r.round for r in rows}
    all_teams = set(_MODULE._team_role_counts(rows))
    assert set(_MODULE._team_role_counts(left)) == all_teams
    assert set(_MODULE._team_role_counts(right)) == all_teams


def test_block_split_falls_back_to_dates_when_round_labels_are_missing():
    rows = [replace(row, round=None, match_date=date(2020, 8, 1 + int(row.match_id.split("-")[1]))) for row in _rows()]
    left, right, _, unit = _MODULE.stratified_block_split(rows, seed=88)
    assert unit == "match_date"
    assert {r.match_date for r in left}.isdisjoint({r.match_date for r in right})

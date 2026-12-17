from omegaplus_engine.learning.dependency_components import build_dependency_components
import pytest


def fixture(fid, home, away, season, block):
    return {
        "fixture_id": fid,
        "home_team_id": home,
        "away_team_id": away,
        "competition_season_id": season,
        "time_block_id": block,
    }


def test_shared_team_connects_fixtures_across_season_blocks():
    result = build_dependency_components([
        fixture("fx-a", "team-1", "team-2", "league-a-2025", "week-1"),
        fixture("fx-b", "team-1", "team-3", "league-b-2025", "week-8"),
        fixture("fx-c", "team-4", "team-5", "league-c-2025", "week-9"),
    ])
    assert result["component_count"] == 2
    assert result["fixture_to_component"]["fx-a"] == result["fixture_to_component"]["fx-b"]
    assert result["fixture_to_component"]["fx-c"] != result["fixture_to_component"]["fx-a"]


def test_competition_season_and_time_block_connect_fixtures():
    result = build_dependency_components([
        fixture("fx-a", "a", "b", "league-2025", "week-1"),
        fixture("fx-b", "c", "d", "league-2025", "week-2"),
        fixture("fx-c", "e", "f", "league-2026", "week-2"),
    ])
    assert result["component_count"] == 1


def test_transitive_closure_connects_dependency_chain():
    result = build_dependency_components([
        fixture("fx-a", "a", "b", "l1-s1", "w1"),
        fixture("fx-b", "b", "c", "l2-s1", "w2"),
        fixture("fx-c", "c", "d", "l3-s1", "w3"),
    ])
    assert result["component_count"] == 1
    assert result["components"][0]["fixture_count"] == 3


def test_deterministic_and_input_order_independent():
    rows = [
        fixture("fx-a", "a", "b", "l1-s1", "w1"),
        fixture("fx-b", "c", "d", "l2-s1", "w2"),
    ]
    assert build_dependency_components(rows) == build_dependency_components(list(reversed(rows)))


def test_rejects_duplicate_fixture_ids():
    row = fixture("fx-a", "a", "b", "l1-s1", "w1")
    with pytest.raises(ValueError, match="duplicate fixture_id"):
        build_dependency_components([row, row])


def test_rejects_same_team_on_both_sides():
    with pytest.raises(ValueError, match="teams must differ"):
        build_dependency_components([fixture("fx-a", "a", "a", "l1-s1", "w1")])


def test_rejects_unknown_or_missing_fields():
    row = fixture("fx-a", "a", "b", "l1-s1", "w1")
    row["unverified"] = "x"
    with pytest.raises(ValueError, match="exact dependency schema"):
        build_dependency_components([row])

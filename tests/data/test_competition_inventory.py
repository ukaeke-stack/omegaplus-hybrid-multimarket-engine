import json

import pytest

from omegaplus_engine.data.competition_inventory import (
    COVERAGE_STAGES,
    PRIORITY_TIERS,
    load_competition_inventory,
    summarize_inventory,
)


def write_inventory(tmp_path, entries):
    path = tmp_path / "inventory.json"
    path.write_text(json.dumps(entries), encoding="utf-8")
    return path


def entry(**overrides):
    value = {
        "competition_id": "england-premier-league",
        "name": "Premier League",
        "priority": "P2",
        "competition_type": "domestic_league",
        "region": "Europe",
        "country": "England",
        "coverage_stage": "not_assessed",
        "source_ids": [],
        "seasons_observed": [],
    }
    value.update(overrides)
    return value


def test_loads_inventory_in_global_priority_order(tmp_path):
    path = write_inventory(tmp_path, [
        entry(competition_id="nigeria-npfl", name="NPFL", priority="P6",
              region="Africa", country="Nigeria"),
        entry(competition_id="world-cup", name="World Cup", priority="P0",
              competition_type="national_team", region="Global", country=None),
    ])
    inventory = load_competition_inventory(path)
    assert list(inventory) == ["world-cup", "nigeria-npfl"]


def test_rejects_duplicate_ids_and_invalid_priority(tmp_path):
    with pytest.raises(ValueError, match="duplicate competition_id"):
        load_competition_inventory(write_inventory(tmp_path, [entry(), entry()]))
    with pytest.raises(ValueError, match="unsupported priority"):
        load_competition_inventory(write_inventory(tmp_path, [entry(priority="P7")]))


def test_rejects_invalid_coverage_and_duplicate_sources(tmp_path):
    with pytest.raises(ValueError, match="unsupported coverage_stage"):
        load_competition_inventory(write_inventory(
            tmp_path, [entry(coverage_stage="complete")]
        ))
    with pytest.raises(ValueError, match="source_ids must not contain duplicates"):
        load_competition_inventory(write_inventory(
            tmp_path, [entry(source_ids=["provider-a", "provider-a"])]
        ))


def test_summary_reports_unknown_coverage_without_inference(tmp_path):
    inventory = load_competition_inventory(write_inventory(
        tmp_path, [entry(), entry(competition_id="npfl", name="NPFL",
                                 priority="P6", region="Africa", country="Nigeria")]
    ))
    report = summarize_inventory(inventory)
    assert report["competition_count"] == 2
    assert report["priority_tiers"]["P2"] == 1
    assert report["priority_tiers"]["P6"] == 1
    assert report["coverage_stages"]["not_assessed"] == 2
    assert report["coverage_stages"]["training_eligible"] == 0
    assert set(report["priority_tiers"]) == set(PRIORITY_TIERS)
    assert set(report["coverage_stages"]) == set(COVERAGE_STAGES)

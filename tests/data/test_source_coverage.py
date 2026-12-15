import json

import pytest

from omegaplus_engine.data.source_coverage import (
    load_source_coverage,
    summarize_source_coverage,
)


def write_registry(tmp_path, entries):
    path = tmp_path / "source-coverage.json"
    path.write_text(json.dumps(entries), encoding="utf-8")
    return path


def source(**overrides):
    item = {
        "source_id": "openfootball_world",
        "coverage_state": "not_assessed",
        "rights_state": "unknown",
        "competition_ids": [],
        "seasons_observed": [],
        "evidence_refs": [],
    }
    item.update(overrides)
    return item


def test_loads_sources_without_claiming_unknown_coverage(tmp_path):
    path = write_registry(tmp_path, [
        source(),
        source(source_id="football_data_co_uk",
               rights_state="research_only_permission_required"),
    ])
    records = load_source_coverage(
        path,
        known_source_ids={"openfootball_world", "football_data_co_uk"},
        known_competition_ids={"england-premier-league"},
    )
    report = summarize_source_coverage(records)
    assert report["source_count"] == 2
    assert report["coverage_states"]["not_assessed"] == 2
    assert report["competition_sources"] == {}
    assert report["rights_states"]["research_only_permission_required"] == 1


def test_rejects_unknown_source_and_competition_ids(tmp_path):
    with pytest.raises(ValueError, match="unknown source_id"):
        load_source_coverage(write_registry(tmp_path, [source(source_id="unknown")]),
                             known_source_ids=set(), known_competition_ids=set())
    with pytest.raises(ValueError, match="unknown competition_ids"):
        load_source_coverage(write_registry(tmp_path, [
            source(coverage_state="candidate_unverified",
                   competition_ids=["not-in-inventory"])
        ]), known_source_ids={"openfootball_world"}, known_competition_ids=set())


def test_verified_coverage_requires_evidence_reference(tmp_path):
    with pytest.raises(ValueError, match="requires at least one evidence"):
        load_source_coverage(write_registry(tmp_path, [
            source(coverage_state="verified",
                   competition_ids=["england-premier-league"])
        ]), known_source_ids={"openfootball_world"},
           known_competition_ids={"england-premier-league"})


def test_not_assessed_cannot_claim_competitions_or_seasons(tmp_path):
    with pytest.raises(ValueError, match="cannot claim"):
        load_source_coverage(write_registry(tmp_path, [
            source(competition_ids=["england-premier-league"])
        ]), known_source_ids={"openfootball_world"},
           known_competition_ids={"england-premier-league"})


def test_rejects_duplicate_source_entries(tmp_path):
    with pytest.raises(ValueError, match="duplicate source_id"):
        load_source_coverage(write_registry(tmp_path, [source(), source()]),
                             known_source_ids={"openfootball_world"},
                             known_competition_ids=set())

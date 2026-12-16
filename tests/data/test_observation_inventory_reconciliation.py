import json
import pytest

from omegaplus_engine.data.competition_inventory import Competition
from omegaplus_engine.data.source_coverage import SourceCoverage
from omegaplus_engine.data.observation_inventory_reconciliation import assess_observation_coverage, load_observation_mappings

def test_maps_only_explicit_labels_and_preserves_states(tmp_path):
    path = tmp_path / "mappings.json"
    path.write_text(json.dumps([{"source_id":"openfootball_world","observed_competition":"Premier Division","competition_id":"england-premier-league","mapping_ref":"review-ticket-17"}]), encoding="utf-8")
    mappings = load_observation_mappings(path, known_source_ids={"openfootball_world"}, known_competition_ids={"england-premier-league", "spain-la-liga"})
    inventory = {
        "england-premier-league": Competition(competition_id="england-premier-league", name="Premier League", priority="P2", competition_type="domestic_league", region="Europe", country="England"),
        "spain-la-liga": Competition(competition_id="spain-la-liga", name="La Liga", priority="P2", competition_type="domestic_league", region="Europe", country="Spain"),
    }
    source = SourceCoverage(source_id="openfootball_world", coverage_state="not_assessed", rights_state="unknown")
    report = assess_observation_coverage({"input_sha256":"abc","source_competition_match_counts":[{"source_id":"openfootball_world","competition_label":"Premier Division","observed_match_rows":42},{"source_id":"openfootball_world","competition_label":"Mystery League","observed_match_rows":3}]}, inventory, {"openfootball_world":source}, mappings)
    assert report["mapped_observation_count"] == 1
    assert report["unmapped_observations"] == [{"source_id":"openfootball_world","competition_label":"Mystery League","observed_match_rows":3}]
    assert report["mapped_observations"][0]["source_coverage_state"] == "not_assessed"
    assert report["mapped_observations"][0]["rights_state"] == "unknown"
    assert report["mapped_observations"][0]["season_completeness"] == "not_assessed"
    assert report["inventory_gaps"][0]["observation_status"] == "observed_source_rows_only"
    assert report["inventory_gaps"][1]["observation_status"] == "no_mapped_source_observations"
    assert report["priority_gap_summary"] == [
        {"priority": "P2", "inventory_competition_count": 2, "with_observed_source_rows": 1, "without_mapped_source_observations": 1},
    ]
    assert report["highest_priority_unobserved_competitions"][0]["competition_id"] == "spain-la-liga"
    assert report["priority_gap_summary"] == [
        {"priority": "P2", "inventory_competition_count": 2, "with_observed_source_rows": 1, "without_mapped_source_observations": 1},
    ]
    assert report["highest_priority_unobserved_competitions"][0]["competition_id"] == "spain-la-liga"
    assert report["state_changes"] == []
    assert report["training_eligibility"] == "not_approved"

def test_rejects_unknown_source_mapping(tmp_path):
    path = tmp_path / "mappings.json"
    path.write_text(json.dumps([{"source_id":"bad_source","observed_competition":"League","competition_id":"unknown","mapping_ref":"review-1"}]), encoding="utf-8")
    with pytest.raises(ValueError, match="unknown source_id"):
        load_observation_mappings(path, known_source_ids=set(), known_competition_ids=set())

def test_rejects_mapping_to_unknown_inventory_competition(tmp_path):
    path = tmp_path / "mappings.json"
    path.write_text(json.dumps([{"source_id":"openfootball_world","observed_competition":"League","competition_id":"unknown","mapping_ref":"review-1"}]), encoding="utf-8")
    with pytest.raises(ValueError, match="unknown competition_id"):
        load_observation_mappings(path, known_source_ids={"openfootball_world"}, known_competition_ids=set())

def test_source_audit_exposes_exact_source_competition_pairs(tmp_path):
    from omegaplus_engine.data.source_observation_audit import audit_source_observations
    row = {"match_id":"m1","competition":"Premier Division","source_id":"openfootball_world","source_path":"a.txt","kickoff_local":"2024-08-01","home_team":"A","away_team":"B","home_goals":1,"away_goals":0}
    source = tmp_path / "rows.jsonl"
    source.write_text(json.dumps(row) + "\n", encoding="utf-8")
    report = audit_source_observations(source)
    assert report["source_competition_match_counts"] == [{"source_id":"openfootball_world","competition_label":"Premier Division","observed_match_rows":1}]

import json
import pytest
from omegaplus_engine.data.coverage_audit import audit_coverage_registries, load_registered_source_ids

def write_json(path, payload):
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path

def test_audits_unknown_states_without_upgrading_them(tmp_path):
    inventory = write_json(tmp_path / "inventory.json", [{"competition_id":"england-premier-league","name":"Premier League","priority":"P2","competition_type":"domestic_league","region":"Europe","country":"England","source_ids":[],"seasons_observed":[]}])
    coverage = write_json(tmp_path / "coverage.json", [{"source_id":"openfootball_world","coverage_state":"not_assessed","rights_state":"unknown","competition_ids":[],"seasons_observed":[],"evidence_refs":[]}])
    sources = write_json(tmp_path / "sources.json", [{"source_id":"openfootball_world","enabled":False}])
    report = audit_coverage_registries(inventory, coverage, sources)
    assert report["audit_status"] == "consistent"
    assert report["validation_scope"] == "registry_declarations_only"
    assert report["inventory"]["coverage_stages"]["not_assessed"] == 1
    assert report["source_coverage"]["coverage_states"]["not_assessed"] == 1
    assert report["source_coverage"]["rights_states"]["unknown"] == 1
    assert report["links"]["declared_source_competition_links"] == 0

def test_audit_fails_on_one_sided_source_link(tmp_path):
    inventory = write_json(tmp_path / "inventory.json", [{"competition_id":"england-premier-league","name":"Premier League","priority":"P2","competition_type":"domestic_league","region":"Europe","country":"England","source_ids":["openfootball_world"],"seasons_observed":[]}])
    coverage = write_json(tmp_path / "coverage.json", [{"source_id":"openfootball_world","coverage_state":"candidate_unverified","rights_state":"unknown","competition_ids":[],"seasons_observed":[],"evidence_refs":[]}])
    sources = write_json(tmp_path / "sources.json", [{"source_id":"openfootball_world","enabled":False}])
    with pytest.raises(ValueError, match="link mismatch"):
        audit_coverage_registries(inventory, coverage, sources)

def test_source_registry_rejects_duplicate_ids(tmp_path):
    path = write_json(tmp_path / "sources.json", [{"source_id":"openfootball_world"},{"source_id":"openfootball_world"}])
    with pytest.raises(ValueError, match="duplicate source_id"):
        load_registered_source_ids(path)

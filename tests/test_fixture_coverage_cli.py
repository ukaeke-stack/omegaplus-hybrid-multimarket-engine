import json
from omegaplus_engine.data.fixture_coverage_cli import main

def test_cli_writes_machine_readable_coverage_report(tmp_path):
    inventory = tmp_path / "inventory.json"
    observations = tmp_path / "observations.json"
    output = tmp_path / "report.json"
    inventory.write_text(json.dumps([{
        "competition_id": "league-1", "season_id": "2025-26",
        "fixture_ids": ["fx-1", "fx-2"],
    }]), encoding="utf-8")
    observations.write_text(json.dumps([{
        "source_id": "provider-a", "competition_id": "league-1",
        "season_id": "2025-26", "provider_fixture_id": "a-1",
        "canonical_fixture_id": "fx-1", "has_final_result": True,
        "available_markets": ["1x2"],
    }]), encoding="utf-8")
    assert main(["--inventory", str(inventory), "--observations", str(observations),
                 "--markets", "1x2", "corners", "--output", str(output)]) == 0
    report, = json.loads(output.read_text(encoding="utf-8"))
    assert report["expected_fixtures"] == 2
    assert report["observed_fixtures"] == 1
    assert report["missing_fixture_ids"] == ["fx-2"]
    assert report["fixtures_with_final_result"] == 1
    assert report["market_coverage"][0]["market"] == "1x2"

def test_cli_rejects_non_boolean_availability_flag(tmp_path):
    inventory = tmp_path / "inventory.json"
    observations = tmp_path / "observations.json"
    output = tmp_path / "report.json"
    inventory.write_text(json.dumps([{"competition_id":"l","season_id":"s","fixture_ids":["f"]}]), encoding="utf-8")
    observations.write_text(json.dumps([{"source_id":"p","competition_id":"l","season_id":"s",
        "provider_fixture_id":"p1","canonical_fixture_id":"f","has_final_result":"yes"}]), encoding="utf-8")
    assert main(["--inventory", str(inventory), "--observations", str(observations),
                 "--markets", "1x2", "--output", str(output)]) == 2
    assert not output.exists()

def test_cli_rejects_unknown_observation_fields(tmp_path):
    inventory = tmp_path / "inventory.json"
    observations = tmp_path / "observations.json"
    output = tmp_path / "report.json"
    inventory.write_text(json.dumps([{"competition_id":"l","season_id":"s","fixture_ids":["f"]}]), encoding="utf-8")
    observations.write_text(json.dumps([{"source_id":"p","competition_id":"l","season_id":"s",
        "provider_fixture_id":"p1","canonical_fixture_id":"f","has_final_result":False,
        "silently_assume_result":True}]), encoding="utf-8")
    assert main(["--inventory", str(inventory), "--observations", str(observations),
                 "--markets", "1x2", "--output", str(output)]) == 2
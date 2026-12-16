import json
from omegaplus_engine.data.observation_inventory_reconciliation_cli import main

def test_cli_writes_reconciliation_report_without_upgrading_registry_states(tmp_path, capsys):
    inventory = [{"competition_id":"england-premier-league","name":"Premier League","priority":"P2","competition_type":"domestic_league","region":"Europe","country":"England","coverage_stage":"not_assessed","source_ids":[],"seasons_observed":[]}]
    sources = [{"source_id":"openfootball_world","enabled":False}]
    coverage = [{"source_id":"openfootball_world","coverage_state":"not_assessed","rights_state":"unknown","competition_ids":[],"seasons_observed":[],"evidence_refs":[]}]
    observations = {"input_sha256":"sha256-test","source_competition_match_counts":[{"source_id":"openfootball_world","competition_label":"Premier Division","observed_match_rows":17}]}
    mappings = [{"source_id":"openfootball_world","observed_competition":"Premier Division","competition_id":"england-premier-league","mapping_ref":"review-123"}]
    paths = {}
    for name, payload in (("inventory",inventory),("sources",sources),("coverage",coverage),("observations",observations),("mappings",mappings)):
        path = tmp_path / f"{name}.json"
        path.write_text(json.dumps(payload), encoding="utf-8")
        paths[name] = str(path)
    output = tmp_path / "report.json"
    code = main(["--observations",paths["observations"],"--inventory",paths["inventory"],"--coverage",paths["coverage"],"--sources",paths["sources"],"--mappings",paths["mappings"],"--output",str(output)])
    assert code == 0
    report = json.loads(output.read_text(encoding="utf-8"))
    assert report["mapped_observation_count"] == 1
    assert report["mapped_observations"][0]["source_coverage_state"] == "not_assessed"
    assert report["mapped_observations"][0]["rights_state"] == "unknown"
    assert report["training_eligibility"] == "not_approved"
    assert capsys.readouterr().out

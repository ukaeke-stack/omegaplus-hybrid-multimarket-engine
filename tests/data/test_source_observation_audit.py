import json

from omegaplus_engine.data.source_observation_audit import audit_source_observations


def match(**changes):
    row = {
        "match_id": "m1", "competition": "Premier Division",
        "kickoff_local": "2024-08-10T15:00", "kickoff_time_precision": "minute",
        "home_team": "Home FC", "away_team": "Away FC",
        "home_goals": 2, "away_goals": 1, "source_id": "openfootball/world",
        "source_path": "world/example/league.txt", "source_line": 12,
    }
    row.update(changes)
    return row


def write_jsonl(path, rows):
    path.write_text("\n".join(json.dumps(row) for row in rows) + "\n", encoding="utf-8")


def test_reports_observed_competition_month_and_precision(tmp_path):
    source = tmp_path / "batch.jsonl"
    write_jsonl(source, [match(), match(match_id="m2", kickoff_local="2025-01-03", kickoff_time_precision="date")])
    report = audit_source_observations(source)
    assert report["rows_read"] == 2
    assert report["competition_match_counts"] == {"Premier Division": 2}
    assert report["competition_observed_coverage"]["Premier Division"]["observed_match_rows"] == 2
    assert report["competition_observed_coverage"]["Premier Division"]["observed_month_count"] == 2
    assert report["competition_observed_coverage"]["Premier Division"]["season_completeness"] == "not_assessed"
    assert report["rows_without_explicit_season"] == 2
    assert report["explicit_season_match_counts"] == {}
    assert report["year_month_match_counts"] == {"2024-08": 1, "2025-01": 1}
    assert report["kickoff_time_precision_counts"] == {"date": 1, "minute": 1}
    assert report["training_eligibility"] == "not_approved"


def test_flags_duplicate_ids_and_conflicting_duplicate_fixtures(tmp_path):
    source = tmp_path / "batch.jsonl"
    write_jsonl(source, [match(), match(home_goals=0)])
    report = audit_source_observations(source)
    assert report["duplicate_match_ids"] == ["m1"]
    assert report["duplicate_fixtures"][0]["score_conflict"] is True


def test_flags_missing_fields_and_invalid_scores(tmp_path):
    source = tmp_path / "batch.jsonl"
    write_jsonl(source, [match(away_team="", home_goals=-1)])
    report = audit_source_observations(source)
    assert report["invalid_score_rows"] == 1
    assert report["missing_or_invalid_field_counts"]["away_team"] == 1
    source.write_text(json.dumps(match(season="2024/25")) + "\\n", encoding="utf-8")
    explicit = audit_source_observations(source)
    assert explicit["explicit_season_match_counts"] == {"Premier Division :: 2024/25": 1}
    assert explicit["rows_without_explicit_season"] == 0


def test_records_malformed_lines_and_writes_immutable_new_report(tmp_path):
    source = tmp_path / "batch.jsonl"
    source.write_text(json.dumps(match()) + "\n{bad json\n", encoding="utf-8")
    output = tmp_path / "audit.json"
    report = audit_source_observations(source, output)
    assert len(report["malformed_json_lines"]) == 1
    assert json.loads(output.read_text())["input_sha256"] == report["input_sha256"]

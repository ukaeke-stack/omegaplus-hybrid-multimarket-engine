import csv
import json
from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.reporting.daily_generator import generate_and_publish_daily_report
from omegaplus_engine.reporting import PredictionPerformanceLedger


UTC = timezone.utc


def write_inputs(tmp_path, *, fixture_status="scheduled", retrieved_after_cutoff=False):
    history_path = tmp_path / "history.csv"
    fixture_path = tmp_path / "fixtures.csv"
    rights_path = tmp_path / "source-rights.json"
    with history_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=[
            "match_id", "kickoff_utc", "competition", "home_team", "away_team",
            "home_goals", "away_goals", "source", "retrieved_at_utc",
        ])
        writer.writeheader()
        for index in range(12):
            kickoff = datetime(2026, 12, 1, tzinfo=UTC) + timedelta(days=index)
            if index < 6:
                home, away = "Home Club", f"Opponent {index}"
            else:
                home, away = f"Opponent {index}", "Away Club"
            writer.writerow({
                "match_id": f"history-{index}",
                "kickoff_utc": kickoff.isoformat(),
                "competition": "Test Premier",
                "home_team": home,
                "away_team": away,
                "home_goals": 2,
                "away_goals": 1,
                "source": "historic-provider",
                "retrieved_at_utc": (kickoff + timedelta(hours=3)).isoformat(),
            })
    fixture_retrieved = "2026-12-16T06:00:00Z"
    if retrieved_after_cutoff:
        fixture_retrieved = "2026-12-16T08:00:00Z"
    with fixture_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=[
            "fixture_id", "kickoff_utc", "competition", "home_team", "away_team",
            "source", "retrieved_at_utc", "status",
        ])
        writer.writeheader()
        writer.writerow({
            "fixture_id": "fixture-upcoming-1",
            "kickoff_utc": "2026-12-16T15:00:00Z",
            "competition": "Test Premier",
            "home_team": "Home Club",
            "away_team": "Away Club",
            "source": "fixture-provider",
            "retrieved_at_utc": fixture_retrieved,
            "status": fixture_status,
        })
    rights_path.write_text(json.dumps({
        "history_source_ids": ["historic-provider"],
        "fixture_source_id": "fixture-provider",
        "history_rights_review_reference": "rights-review-history-01",
        "fixture_rights_review_reference": "rights-review-fixtures-01",
    }), encoding="utf-8")
    return history_path, fixture_path, rights_path


def run_generation(tmp_path, inputs, **overrides):
    history, fixtures, rights = inputs
    return generate_and_publish_daily_report(
        history_csv=history,
        fixtures_csv=fixtures,
        source_manifest_json=rights,
        report_id="real-research-report-2026-12-16",
        minimum_training_rows=overrides.pop("minimum_training_rows", 10),
        json_output=tmp_path / "generated" / "report.json",
        markdown_output=tmp_path / "published" / "report.md",
        ledger_path=tmp_path / "data" / "performance.sqlite",
        forecast_at_utc=datetime(2026, 12, 16, 7, 0, tzinfo=UTC),
        **overrides,
    )


def test_generates_and_publishes_from_supplied_timestamped_source_files(tmp_path):
    inputs = write_inputs(tmp_path)
    result = run_generation(tmp_path, inputs)

    assert result["training_rows"] == 12
    assert result["eligible_fixtures"] == 1
    assert result["forecast_status"] == "research_only_not_validated_or_authorized"
    report = json.loads((tmp_path / "generated" / "report.json").read_text(encoding="utf-8"))
    assert report["selections"][0]["match_id"] == "fixture-upcoming-1"
    assert report["selections"][0]["market"] == "over_2_5"
    assert 0 <= report["selections"][0]["confidence_pct"] <= 100
    assert report["source_manifest"]["model_validation_status"] == "not_established"
    assert (tmp_path / "published" / "report.md").is_file()

    ledger = PredictionPerformanceLedger(tmp_path / "data" / "performance.sqlite")
    history = ledger.report_history("real-research-report-2026-12-16")
    assert len(history["selections"]) == 1
    assert history["selections"][0]["match_id"] == "fixture-upcoming-1"


def test_excludes_completed_fixtures_and_does_not_create_forecast_for_them(tmp_path):
    inputs = write_inputs(tmp_path, fixture_status="finished")
    with pytest.raises(ValueError, match="no eligible future scheduled fixtures"):
        run_generation(tmp_path, inputs)
    assert not (tmp_path / "data" / "performance.sqlite").exists()


def test_rejects_fixture_snapshot_retrieved_after_forecast_cutoff(tmp_path):
    inputs = write_inputs(tmp_path, retrieved_after_cutoff=True)
    with pytest.raises(ValueError, match="retrieved after forecast time"):
        run_generation(tmp_path, inputs)


def test_rejects_history_sources_not_in_rights_manifest(tmp_path):
    inputs = write_inputs(tmp_path)
    history = inputs[0]
    text = history.read_text(encoding="utf-8").replace("historic-provider", "unreviewed-provider")
    history.write_text(text, encoding="utf-8")
    with pytest.raises(ValueError, match="not covered by the source-rights manifest"):
        run_generation(tmp_path, inputs)


def test_rejects_insufficient_point_in_time_training_history(tmp_path):
    inputs = write_inputs(tmp_path)
    with pytest.raises(ValueError, match="eligible; minimum_training_rows=20"):
        run_generation(tmp_path, inputs, minimum_training_rows=20)


def test_changed_generation_cannot_overwrite_published_report_artifacts(tmp_path):
    inputs = write_inputs(tmp_path)
    run_generation(tmp_path, inputs)
    json_path = tmp_path / "generated" / "report.json"
    markdown_path = tmp_path / "published" / "report.md"
    original_json = json_path.read_text(encoding="utf-8")
    original_markdown = markdown_path.read_text(encoding="utf-8")

    with pytest.raises(ValueError, match="report_id already exists with different published content"):
        run_generation(tmp_path, inputs, half_life_days=60.0)

    assert json_path.read_text(encoding="utf-8") == original_json
    assert markdown_path.read_text(encoding="utf-8") == original_markdown


def test_identical_generation_retry_reuses_immutable_report(tmp_path):
    inputs = write_inputs(tmp_path)
    first = run_generation(tmp_path, inputs)
    second = run_generation(tmp_path, inputs)
    assert first["publication"]["report_fingerprint"] == second["publication"]["report_fingerprint"]
    assert second["publication"]["ledger_status"] == "existing_report_reused"


def test_rejects_credentials_in_source_manifest_before_publication(tmp_path):
    inputs = write_inputs(tmp_path)
    rights = json.loads(inputs[2].read_text(encoding="utf-8"))
    rights["api_key"] = "must-not-be-persisted"
    inputs[2].write_text(json.dumps(rights), encoding="utf-8")
    with pytest.raises(ValueError, match="credential-like field"):
        run_generation(tmp_path, inputs)
    assert not (tmp_path / "data" / "performance.sqlite").exists()


def test_generator_rejects_output_path_collisions_with_inputs(tmp_path):
    inputs = write_inputs(tmp_path)
    history, fixtures, rights = inputs
    with pytest.raises(ValueError, match="must not overwrite any source input"):
        generate_and_publish_daily_report(
            history_csv=history, fixtures_csv=fixtures, source_manifest_json=rights,
            report_id="collision-report", minimum_training_rows=10,
            json_output=history, markdown_output=tmp_path / "published.md",
            ledger_path=tmp_path / "ledger.sqlite",
            forecast_at_utc=datetime(2026, 12, 16, 7, 0, tzinfo=UTC),
        )

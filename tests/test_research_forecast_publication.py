from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.reporting.research_forecast import (
    ResearchFixture,
    generate_and_publish_research_over25_report,
)
from omegaplus_engine.strategy.contracts import StrategyCandidate


class RecordingPublisher:
    def __init__(self):
        self.kwargs = None

    def publish(self, **kwargs):
        self.kwargs = kwargs
        return {"status": "report_published", "report_id": "recorded-report"}


def candidate():
    return StrategyCandidate(
        market_id="over_2_5",
        strategy_family="poisson_decay",
        parameters={"half_life_days": 90, "prior_strength": 8},
        code_version="test-version",
        hypothesis="test-only research hypothesis",
    )


def history_rows():
    cutoff = datetime(2026, 12, 1, tzinfo=timezone.utc)
    rows = []
    for index, (home, away, hg, ag) in enumerate([
        ("Home FC", "Away FC", 2, 1),
        ("Away FC", "Home FC", 1, 2),
        ("Home FC", "Other FC", 3, 0),
        ("Other FC", "Away FC", 1, 2),
    ]):
        kickoff = cutoff - timedelta(days=30 - index)
        rows.append(MatchRecord(
            match_id=f"history-{index}",
            kickoff_utc=kickoff,
            competition="Test League",
            home_team=home,
            away_team=away,
            home_goals=hg,
            away_goals=ag,
            source="reviewed-test-source",
            retrieved_at_utc=kickoff + timedelta(hours=2),
            result_state="final",
        ))
    return rows


def fixture():
    return ResearchFixture(
        match_id="upcoming-1",
        competition="Test League",
        home_team="Home FC",
        away_team="Away FC",
        kickoff_utc=datetime(2026, 12, 20, 15, tzinfo=timezone.utc),
        source_refs=("https://fixtures.example.test/match/1",),
    )


def manifest():
    return {
        "rights_review_status": "approved",
        "permitted_use": ["research_forecasting"],
        "reviewed_at_utc": "2026-12-01T00:00:00Z",
        "sources": ["reviewed-test-source"],
    }


def test_generates_and_publishes_research_only_over25_report():
    publisher = RecordingPublisher()
    result = generate_and_publish_research_over25_report(
        history_rows(), [fixture()], candidate(),
        fit_cutoff_utc=datetime(2026, 12, 1, tzinfo=timezone.utc),
        generated_at_utc=datetime(2026, 12, 16, 10, tzinfo=timezone.utc),
        source_manifest=manifest(),
        publisher=publisher,
    )
    assert result["status"] == "research_report_published_not_validated"
    assert result["production_eligible"] is False
    assert result["deployment_authorized"] is False
    assert result["selection_count"] == 1
    assert publisher.kwargs["report_type"] == "omegaplus_over25"
    selection = publisher.kwargs["selections"][0]
    assert selection["market"] == "over_2_5"
    assert selection["selection"] == "Over 2.5 goals"
    assert 0 <= selection["confidence_pct"] <= 100
    assert publisher.kwargs["source_manifest"]["calibration_status"] == "not_calibrated"


def test_rejects_unreviewed_or_unpermitted_source_manifest():
    publisher = RecordingPublisher()
    bad = manifest()
    bad["rights_review_status"] = "pending"
    with pytest.raises(ValueError, match="rights_review_status"):
        generate_and_publish_research_over25_report(
            history_rows(), [fixture()], candidate(),
            fit_cutoff_utc=datetime(2026, 12, 1, tzinfo=timezone.utc),
            generated_at_utc=datetime(2026, 12, 16, 10, tzinfo=timezone.utc),
            source_manifest=bad, publisher=publisher,
        )


def test_rejects_forecast_after_kickoff_and_duplicate_fixtures():
    publisher = RecordingPublisher()
    with pytest.raises(ValueError, match="before its fixture kickoff"):
        generate_and_publish_research_over25_report(
            history_rows(), [fixture()], candidate(),
            fit_cutoff_utc=datetime(2026, 12, 1, tzinfo=timezone.utc),
            generated_at_utc=datetime(2026, 12, 21, 10, tzinfo=timezone.utc),
            source_manifest=manifest(), publisher=publisher,
        )
    with pytest.raises(ValueError, match="duplicate match_id"):
        generate_and_publish_research_over25_report(
            history_rows(), [fixture(), fixture()], candidate(),
            fit_cutoff_utc=datetime(2026, 12, 1, tzinfo=timezone.utc),
            generated_at_utc=datetime(2026, 12, 16, 10, tzinfo=timezone.utc),
            source_manifest=manifest(), publisher=publisher,
        )


def test_rejects_naive_fit_cutoff_and_missing_fixture_source_refs():
    publisher = RecordingPublisher()
    with pytest.raises(ValueError, match="fit_cutoff_utc"):
        generate_and_publish_research_over25_report(
            history_rows(), [fixture()], candidate(),
            fit_cutoff_utc=datetime(2026, 12, 1),
            generated_at_utc=datetime(2026, 12, 16, 10, tzinfo=timezone.utc),
            source_manifest=manifest(), publisher=publisher,
        )
    bad_fixture = ResearchFixture(
        match_id="upcoming-2", competition="Test League",
        home_team="Home FC", away_team="Away FC",
        kickoff_utc=datetime(2026, 12, 20, 15, tzinfo=timezone.utc),
        source_refs=("https://fixtures.example.test/match/2",),
    )
    assert bad_fixture.source_refs
    with pytest.raises(ValueError, match="at least one source reference"):
        ResearchFixture(
            match_id="upcoming-3", competition="Test League",
            home_team="Home FC", away_team="Away FC",
            kickoff_utc=datetime(2026, 12, 20, 15, tzinfo=timezone.utc),
            source_refs=(),
        )



def test_requires_final_history_and_source_manifest_coverage():
    publisher = RecordingPublisher()
    rows = history_rows()
    rows[0] = MatchRecord(
        match_id=rows[0].match_id,
        kickoff_utc=rows[0].kickoff_utc,
        competition=rows[0].competition,
        home_team=rows[0].home_team,
        away_team=rows[0].away_team,
        home_goals=rows[0].home_goals,
        away_goals=rows[0].away_goals,
        source=rows[0].source,
        retrieved_at_utc=rows[0].retrieved_at_utc,
        result_state=None,
    )
    with pytest.raises(ValueError, match="final result state"):
        generate_and_publish_research_over25_report(
            rows, [fixture()], candidate(),
            fit_cutoff_utc=datetime(2026, 12, 1, tzinfo=timezone.utc),
            generated_at_utc=datetime(2026, 12, 16, 10, tzinfo=timezone.utc),
            source_manifest=manifest(), publisher=publisher,
        )

    bad_manifest = manifest()
    bad_manifest["sources"] = ["another-source"]
    with pytest.raises(ValueError, match="does not cover"):
        generate_and_publish_research_over25_report(
            history_rows(), [fixture()], candidate(),
            fit_cutoff_utc=datetime(2026, 12, 1, tzinfo=timezone.utc),
            generated_at_utc=datetime(2026, 12, 16, 10, tzinfo=timezone.utc),
            source_manifest=bad_manifest, publisher=publisher,
        )

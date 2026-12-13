from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from omegaplus_engine.data.forecast_registry import ForecastRegistry
from omegaplus_engine.data.market_odds import MarketQuote
from omegaplus_engine.evaluation.score_settlement import MatchScoreResult

T = datetime(2026, 12, 13, 12, tzinfo=timezone.utc)
BUNDLE = {
    "fixture": {"fixture_id": "fx-1"}, "generated_at_utc": T.isoformat(),
    "production_approved": False, "model_metadata": {"model": "hybrid"},
    "forecasts": {"match_result_1x2": {
        "outcomes": ["home", "draw", "away"],
        "raw_probabilities": {"home": .5, "draw": .25, "away": .25},
        "probabilities": {"home": .52, "draw": .23, "away": .25},
        "calibration_applied": True, "readiness_status": "shadow_candidate",
        "production_eligible": False,
    }},
}


def setup_registry(tmp_path):
    registry = ForecastRegistry(tmp_path / "registry.sqlite")
    forecast_id = registry.register_bundle(
        BUNDLE, model_version="hybrid-v1", kickoff_utc=T + timedelta(hours=1)
    )[0]
    quotes = tuple(MarketQuote(
        match_id="fx-1", source="provider", bookmaker="book-a",
        market="match_result_1x2", selection=selection, period="full_time",
        line=None, decimal_odds=Decimal(odds), quote_phase="snapshot",
        quoted_at_utc=T - timedelta(minutes=5), retrieved_at_utc=T,
    ) for selection, odds in (("home", "2.1"), ("draw", "3.2"), ("away", "3.8")))
    registry.attach_quote_snapshot(
        forecast_id, quotes, expected_selections=("home", "draw", "away")
    )
    return registry, forecast_id, quotes


def score(home=2, away=1, *, source_id="result-feed-77", settled_at=None):
    return MatchScoreResult(
        match_id="fx-1", full_time_home_goals=home, full_time_away_goals=away,
        first_half_home_goals=1, first_half_away_goals=0,
        settled_at_utc=settled_at or T + timedelta(hours=3),
        settlement_source="verified-provider", settlement_record_id=source_id,
    )


def test_result_version_settles_forecast_against_archived_quote(tmp_path):
    registry, forecast_id, quotes = setup_registry(tmp_path)
    result_id = registry.register_result_version(
        score(), revision=1, source_verified=True, evidence_ref="provider://result/77"
    )
    settlement_id = registry.settle_forecast(
        forecast_id, result_id, quotes, expected_selections=("home", "draw", "away")
    )
    assert registry.settle_forecast(
        forecast_id, result_id, quotes, expected_selections=("home", "draw", "away")
    ) == settlement_id
    settlements = registry.list_forecast_settlements(forecast_id)
    assert len(settlements) == 1
    assert settlements[0]["winning_selection"] == "home"
    forecast = registry.get_forecast(forecast_id)
    assert forecast["current_state"] == "settled"
    assert len(forecast["events"]) == 1


def test_result_correction_appends_new_version_and_new_settlement(tmp_path):
    registry, forecast_id, quotes = setup_registry(tmp_path)
    first = registry.register_result_version(
        score(2, 1), revision=1, source_verified=True, evidence_ref="provider://result/77"
    )
    registry.settle_forecast(
        forecast_id, first, quotes, expected_selections=("home", "draw", "away")
    )
    corrected = registry.register_result_version(
        score(0, 2, settled_at=T + timedelta(hours=4)), revision=2,
        source_verified=True, evidence_ref="provider://result/77/revision-2",
        correction_of=first,
    )
    registry.settle_forecast(
        forecast_id, corrected, quotes, expected_selections=("home", "draw", "away")
    )
    assert len(registry.list_result_versions("fx-1")) == 2
    settlements = registry.list_forecast_settlements(forecast_id)
    assert [row["winning_selection"] for row in settlements] == ["home", "away"]
    assert registry.get_forecast(forecast_id)["current_state"] == "settled"


def test_rejects_unverified_result_claim(tmp_path):
    registry, _, _ = setup_registry(tmp_path)
    with pytest.raises(ValueError, match="source-verified"):
        registry.register_result_version(
            score(), revision=1, source_verified=False, evidence_ref="unverified"
        )


def test_rejects_nonsequential_or_identity_changing_correction(tmp_path):
    registry, _, _ = setup_registry(tmp_path)
    first = registry.register_result_version(
        score(), revision=1, source_verified=True, evidence_ref="provider://result/77"
    )
    with pytest.raises(ValueError, match="increment by exactly one"):
        registry.register_result_version(
            score(1, 1), revision=3, source_verified=True,
            evidence_ref="provider://result/77/revision-3", correction_of=first,
        )
    with pytest.raises(ValueError, match="preserve fixture and source record identity"):
        registry.register_result_version(
            score(source_id="different-record"), revision=2, source_verified=True,
            evidence_ref="provider://result/77/revision-2", correction_of=first,
        )


def test_rejects_result_for_another_fixture(tmp_path):
    registry, forecast_id, quotes = setup_registry(tmp_path)
    wrong = MatchScoreResult(
        match_id="other-fixture", full_time_home_goals=2, full_time_away_goals=1,
        first_half_home_goals=1, first_half_away_goals=0,
        settled_at_utc=T + timedelta(hours=3), settlement_source="provider",
        settlement_record_id="other-result",
    )
    result_id = registry.register_result_version(
        wrong, revision=1, source_verified=True, evidence_ref="provider://result/other"
    )
    with pytest.raises(ValueError, match="fixture does not match"):
        registry.settle_forecast(
            forecast_id, result_id, quotes, expected_selections=("home", "draw", "away")
        )


def test_rejects_quotes_not_archived_for_forecast(tmp_path):
    registry, forecast_id, quotes = setup_registry(tmp_path)
    result_id = registry.register_result_version(
        score(), revision=1, source_verified=True, evidence_ref="provider://result/77"
    )
    altered = tuple(
        MarketQuote(
            match_id=q.match_id, source=q.source, bookmaker=q.bookmaker, market=q.market,
            selection=q.selection, period=q.period, line=q.line,
            decimal_odds=Decimal("9.9"), quote_phase=q.quote_phase,
            quoted_at_utc=q.quoted_at_utc, retrieved_at_utc=q.retrieved_at_utc,
        ) for q in quotes
    )
    with pytest.raises(ValueError, match="differ from the archived"):
        registry.settle_forecast(
            forecast_id, result_id, altered, expected_selections=("home", "draw", "away")
        )


def test_rejects_result_settled_before_kickoff(tmp_path):
    registry, forecast_id, quotes = setup_registry(tmp_path)
    early = registry.register_result_version(
        score(settled_at=T + timedelta(minutes=30)), revision=1,
        source_verified=True, evidence_ref="provider://result/early",
    )
    with pytest.raises(ValueError, match="precedes fixture kickoff"):
        registry.settle_forecast(
            forecast_id, early, quotes, expected_selections=("home", "draw", "away")
        )

def test_rejects_quote_retrieval_timestamp_different_from_archived_snapshot(tmp_path):
    registry, forecast_id, quotes = setup_registry(tmp_path)
    result_id = registry.register_result_version(
        score(), revision=1, source_verified=True, evidence_ref="provider://result/77"
    )
    altered = tuple(
        MarketQuote(
            match_id=q.match_id, source=q.source, bookmaker=q.bookmaker, market=q.market,
            selection=q.selection, period=q.period, line=q.line,
            decimal_odds=q.decimal_odds, quote_phase=q.quote_phase,
            quoted_at_utc=q.quoted_at_utc,
            retrieved_at_utc=q.retrieved_at_utc + timedelta(seconds=1),
        ) for q in quotes
    )
    with pytest.raises(ValueError, match="retrieval timestamp differs"):
        registry.settle_forecast(
            forecast_id, result_id, altered, expected_selections=("home", "draw", "away")
        )

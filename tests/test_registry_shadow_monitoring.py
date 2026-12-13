from datetime import datetime, timedelta, timezone
from decimal import Decimal

from omegaplus_engine.data.forecast_registry import ForecastRegistry
from omegaplus_engine.data.market_odds import MarketQuote
from omegaplus_engine.evaluation.score_settlement import MatchScoreResult
from omegaplus_engine.evaluation.shadow_monitoring import (
    build_registry_shadow_monitoring_report,
)

T = datetime(2026, 12, 13, 12, tzinfo=timezone.utc)
KICKOFF = T + timedelta(hours=1)


def _bundle(fixture_id, market_id, outcomes, probabilities):
    return {
        "fixture": {"fixture_id": fixture_id},
        "generated_at_utc": T.isoformat(),
        "production_approved": False,
        "model_metadata": {"model": "hybrid"},
        "forecasts": {
            market_id: {
                "outcomes": outcomes,
                "raw_probabilities": probabilities,
                "probabilities": probabilities,
                "calibration_applied": False,
                "readiness_status": "shadow_candidate",
                "production_eligible": False,
            }
        },
    }


def _quotes(fixture_id, market_id, prices, line=None):
    return tuple(
        MarketQuote(
            match_id=fixture_id,
            source="provider",
            bookmaker="book-a",
            market=market_id,
            selection=selection,
            period="full_time",
            line=line,
            decimal_odds=Decimal(price),
            quote_phase="snapshot",
            quoted_at_utc=T - timedelta(minutes=5),
            retrieved_at_utc=T,
        )
        for selection, price in prices
    )


def test_registry_adapter_scores_settled_and_keeps_voided_unsettled_visible(tmp_path):
    registry = ForecastRegistry(tmp_path / "registry.sqlite")

    over_id = registry.register_bundle(
        _bundle("fx-over", "over_2_5", ["over", "under"], {"over": .6, "under": .4}),
        model_version="hybrid-v1",
        kickoff_utc=KICKOFF,
    )[0]
    over_quotes = _quotes("fx-over", "over_2_5", [("over", "2.0"), ("under", "1.9")], line=Decimal("2.5"))
    registry.attach_quote_snapshot(
        over_id, over_quotes, expected_selections=("over", "under")
    )
    registry.append_event(over_id, "shadowed", occurred_at_utc=KICKOFF)
    result_id = registry.register_result_version(
        MatchScoreResult(
            match_id="fx-over",
            full_time_home_goals=2,
            full_time_away_goals=1,
            first_half_home_goals=1,
            first_half_away_goals=0,
            settled_at_utc=KICKOFF + timedelta(hours=2),
            settlement_source="verified-provider",
            settlement_record_id="result-over",
        ),
        revision=1,
        source_verified=True,
        evidence_ref="provider://result-over",
    )
    registry.settle_forecast(
        over_id, result_id, over_quotes, expected_selections=("over", "under")
    )

    voided_id = registry.register_bundle(
        _bundle(
            "fx-voided",
            "match_result_1x2",
            ["home", "draw", "away"],
            {"home": .5, "draw": .25, "away": .25},
        ),
        model_version="hybrid-v1",
        kickoff_utc=KICKOFF,
    )[0]
    registry.append_event(
        voided_id, "voided", occurred_at_utc=KICKOFF + timedelta(minutes=5)
    )

    unsettled_id = registry.register_bundle(
        _bundle("fx-unsettled", "over_2_5", ["over", "under"], {"over": .55, "under": .45}),
        model_version="hybrid-v1",
        kickoff_utc=KICKOFF,
    )[0]

    assert set(registry.list_forecast_ids()) == {over_id, voided_id, unsettled_id}
    report = build_registry_shadow_monitoring_report(registry)
    by_market = {row["market_id"]: row for row in report["market_groups"]}

    assert by_market["over_2_5"]["coverage"] == {
        "forecast_records": 2,
        "settled_records": 1,
        "unsettled_records": 1,
        "voided_records": 0,
        "unresolved_records": 0,
        "scored_records": 1,
    }
    assert by_market["over_2_5"]["calibrated_probability_metrics"]["accuracy"] == 1.0
    assert by_market["match_result_1x2"]["coverage"]["voided_records"] == 1
    assert report["totals"]["forecast_records"] == 3
    assert report["production_approval"] is False
    audit = {row["forecast_id"]: row for row in report["audit_records"]}
    assert audit[over_id]["result_version_id"] == result_id
    assert audit[over_id]["quote_snapshot_id"] is not None
    assert audit[over_id]["settlement_evidence_ref"] == "provider://result-over"
    assert audit[voided_id]["quote_snapshot_id"] is None


def test_registry_adapter_accepts_explicit_forecast_subset_and_rejects_duplicates(tmp_path):
    registry = ForecastRegistry(tmp_path / "registry.sqlite")
    forecast_id = registry.register_bundle(
        _bundle("fx-one", "over_2_5", ["over", "under"], {"over": .5, "under": .5}),
        model_version="hybrid-v1",
        kickoff_utc=KICKOFF,
    )[0]

    report = build_registry_shadow_monitoring_report(registry, [forecast_id])
    assert report["totals"]["forecast_records"] == 1
    assert report["totals"]["unsettled_records"] == 1

    try:
        build_registry_shadow_monitoring_report(registry, [forecast_id, forecast_id])
    except ValueError as exc:
        assert "duplicates" in str(exc)
    else:
        raise AssertionError("duplicate forecast IDs must be rejected")



def test_registry_adapter_uses_latest_result_correction_and_preserves_evidence(tmp_path):
    registry = ForecastRegistry(tmp_path / "registry.sqlite")
    forecast_id = registry.register_bundle(
        _bundle("fx-corrected", "over_2_5", ["over", "under"], {"over": .6, "under": .4}),
        model_version="hybrid-v1",
        kickoff_utc=KICKOFF,
    )[0]
    quotes = _quotes(
        "fx-corrected", "over_2_5",
        [("over", "2.0"), ("under", "1.9")], line=Decimal("2.5")
    )
    registry.attach_quote_snapshot(
        forecast_id, quotes, expected_selections=("over", "under")
    )
    registry.append_event(forecast_id, "shadowed", occurred_at_utc=KICKOFF)

    first = registry.register_result_version(
        MatchScoreResult(
            match_id="fx-corrected", full_time_home_goals=2, full_time_away_goals=1,
            first_half_home_goals=1, first_half_away_goals=0,
            settled_at_utc=KICKOFF + timedelta(hours=2),
            settlement_source="verified-provider", settlement_record_id="corrected-result",
        ),
        revision=1, source_verified=True, evidence_ref="provider://revision-1",
    )
    registry.settle_forecast(
        forecast_id, first, quotes, expected_selections=("over", "under")
    )

    second = registry.register_result_version(
        MatchScoreResult(
            match_id="fx-corrected", full_time_home_goals=1, full_time_away_goals=0,
            first_half_home_goals=1, first_half_away_goals=0,
            settled_at_utc=KICKOFF + timedelta(hours=3),
            settlement_source="verified-provider", settlement_record_id="corrected-result",
        ),
        revision=2, source_verified=True, evidence_ref="provider://revision-2",
        correction_of=first,
    )
    registry.settle_forecast(
        forecast_id, second, quotes, expected_selections=("over", "under")
    )

    report = build_registry_shadow_monitoring_report(registry)
    row = report["market_groups"][0]
    audit = report["audit_records"][0]
    assert row["calibrated_probability_metrics"]["accuracy"] == 0.0
    assert audit["result_version_id"] == second
    assert audit["result_revision"] == 2
    assert audit["settlement_evidence_ref"] == "provider://revision-2"
    assert audit["quote_snapshot_id"] is not None


def test_registry_adapter_rejects_string_as_forecast_id_sequence(tmp_path):
    registry = ForecastRegistry(tmp_path / "registry.sqlite")
    try:
        build_registry_shadow_monitoring_report(registry, "not-a-list")
    except ValueError as exc:
        assert "not a string" in str(exc)
    else:
        raise AssertionError("a bare string must not be accepted as forecast ID sequence")

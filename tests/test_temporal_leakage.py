from datetime import date, datetime, timezone
from decimal import Decimal

from omegaplus_engine.data.availability import ResultAvailability, write_availability_ledger
from omegaplus_engine.data.market_odds import MarketQuote
from omegaplus_engine.data.schema_v2 import CanonicalMatchV2, write_v2_snapshot
from omegaplus_engine.data.temporal_leakage import audit_temporal_leakage


UTC = timezone.utc
KICKOFF = datetime(2025, 8, 1, 18, tzinfo=UTC)
RETRIEVED = datetime(2026, 12, 13, tzinfo=UTC)


def fixture():
    return CanonicalMatchV2(
        "m1", "league", "League", "England", "2025-26", None,
        date(2025, 8, 1), KICKOFF, "timestamp", "Home", "Away", 2, 1,
        "import", RETRIEVED, "Provider", "https://example.org", "CC0",
    )


def availability(available_at):
    return ResultAvailability(
        "m1", "v1", available_at, RETRIEVED, "archived_observation",
        "https://archive.example/result", "provider",
    )


def quote(quoted_at, retrieved_at=RETRIEVED):
    return MarketQuote(
        "m1", "odds-provider", "book-a", "h2h", "Home", "full_time",
        None, Decimal("2.1"), "snapshot", quoted_at, retrieved_at,
    )


def run(tmp_path, *, cutoff, result_at, quoted_at, retrieved_at=RETRIEVED):
    matches = tmp_path / "matches.csv"
    predictions = tmp_path / "predictions.csv"
    availability_file = tmp_path / "availability.csv"
    odds_file = tmp_path / "odds.csv"
    write_v2_snapshot([fixture()], matches)
    predictions.write_text(
        "prediction_id,match_id,prediction_cutoff_utc\\n"
        f"p1,m1,{cutoff.isoformat()}\\n", encoding="utf-8"
    )
    write_availability_ledger([availability(result_at)], availability_file)
    import csv
    with odds_file.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=[
            "match_id", "source", "bookmaker", "market", "selection", "period",
            "line", "decimal_odds", "quote_phase", "quoted_at_utc", "retrieved_at_utc",
        ])
        writer.writeheader()
        q = quote(quoted_at, retrieved_at)
        writer.writerow({
            "match_id": q.match_id, "source": q.source, "bookmaker": q.bookmaker,
            "market": q.market, "selection": q.selection, "period": q.period,
            "line": "", "decimal_odds": str(q.decimal_odds), "quote_phase": q.quote_phase,
            "quoted_at_utc": q.quoted_at_utc.isoformat(), "retrieved_at_utc": q.retrieved_at_utc.isoformat(),
        })
    return audit_temporal_leakage(matches, predictions, availability_file, odds_file)


def test_clean_cutoff_has_no_result_visible_and_quote_is_pre_match(tmp_path):
    report = run(
        tmp_path, cutoff=datetime(2025, 8, 1, 16, tzinfo=UTC),
        result_at=datetime(2025, 8, 1, 19, tzinfo=UTC),
        quoted_at=datetime(2025, 8, 1, 15, tzinfo=UTC),
    )
    assert report.predictions_with_result_visible_at_cutoff == 0
    assert report.predictions_with_odds_after_cutoff == 0
    assert report.predictions_with_odds_at_or_after_kickoff == 0


def test_result_available_before_cutoff_is_flagged(tmp_path):
    report = run(
        tmp_path, cutoff=datetime(2025, 8, 1, 20, tzinfo=UTC),
        result_at=datetime(2025, 8, 1, 19, tzinfo=UTC),
        quoted_at=datetime(2025, 8, 1, 15, tzinfo=UTC),
    )
    assert report.predictions_with_result_visible_at_cutoff == 1


def test_future_and_inplay_odds_are_flagged_separately(tmp_path):
    report = run(
        tmp_path, cutoff=datetime(2025, 8, 1, 16, tzinfo=UTC),
        result_at=datetime(2025, 8, 1, 19, tzinfo=UTC),
        quoted_at=datetime(2025, 8, 1, 18, tzinfo=UTC),
    )
    assert report.predictions_with_odds_after_cutoff == 1
    assert report.predictions_with_odds_at_or_after_kickoff == 1


def test_prediction_after_kickoff_and_late_retrieval_are_reported(tmp_path):
    report = run(
        tmp_path, cutoff=datetime(2025, 8, 1, 19, tzinfo=UTC),
        result_at=datetime(2025, 8, 1, 20, tzinfo=UTC),
        quoted_at=datetime(2025, 8, 1, 17, tzinfo=UTC),
    )
    assert report.prediction_after_kickoff_count == 1
    assert report.predictions_with_odds_retrieved_after_cutoff == 1

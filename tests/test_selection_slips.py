from datetime import datetime, timedelta, timezone

import pytest
from dataclasses import replace

from omegaplus_engine.slips import (
    AnalyzedSelection,
    BookingCodeUnavailable,
    SelectionSlip,
    SportyBetBookingCodeService,
    render_slip_jpeg,
    validate_slip_for_export,
)


NOW = datetime(2026, 12, 18, 12, tzinfo=timezone.utc)


def selection(index=1, *, kickoff=None, valid_until=None, odds=1.8):
    return AnalyzedSelection(
        forecast_id=f"forecast-{index}",
        fixture_id=f"fixture-{index}",
        competition="Premier Division",
        home_team=f"Home {index}",
        away_team=f"Away {index}",
        kickoff_at=kickoff or NOW + timedelta(hours=3),
        market_id="over_2_5",
        market_label="Over 2.5 Goals",
        selection="Over 2.5",
        decimal_odds=odds,
        analyzed_at=NOW - timedelta(minutes=10),
        valid_until=valid_until or NOW + timedelta(hours=2),
    )


def slip(*items):
    return SelectionSlip("slip-abc", "user-123", tuple(items), NOW)


def test_combined_odds_and_missing_price():
    assert slip(selection(1), selection(2)).combined_decimal_odds == 3.24
    assert slip(selection(1), selection(2, odds=None)).combined_decimal_odds is None


def test_rejects_duplicate_forecast_id():
    with pytest.raises(ValueError, match="duplicate forecast selection"):
        slip(selection(1), selection(1))


def test_rejects_multiple_selections_for_same_fixture():
    first = selection(1)
    second = replace(selection(2), fixture_id=first.fixture_id)
    with pytest.raises(ValueError, match="one selection per fixture"):
        slip(first, second)


def test_stale_or_started_selections_block_export():
    stale = selection(1, valid_until=NOW - timedelta(seconds=1))
    assert "forecast_expired:forecast-1" in validate_slip_for_export(slip(stale), now=NOW)
    started = selection(2, kickoff=NOW)
    assert "fixture_started_or_finished:fixture-2" in validate_slip_for_export(
        slip(started), now=NOW
    )


def test_sportybet_code_is_not_fabricated():
    with pytest.raises(BookingCodeUnavailable, match="not connected or authorized"):
        SportyBetBookingCodeService().create(slip(selection()))


def test_jpeg_export_is_valid_image():
    from PIL import Image
    from io import BytesIO

    data = render_slip_jpeg(slip(selection(1), selection(2)), now=NOW)
    image = Image.open(BytesIO(data))
    assert image.format == "JPEG"
    assert image.size[0] == 1080


def test_unverified_selection_rejected():
    with pytest.raises(ValueError, match="only verified"):
        selection(1).__class__(
            forecast_id="x", fixture_id="x", competition="C", home_team="H",
            away_team="A", kickoff_at=NOW + timedelta(hours=2), market_id="m",
            market_label="Market", selection="Pick", decimal_odds=1.5,
            analyzed_at=NOW, valid_until=NOW + timedelta(hours=1),
            source_status="unverified",
        )

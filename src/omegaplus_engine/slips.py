"""User-built multi-selection slips from previously analyzed OMEGAPLUS forecasts.

This module creates a portable ticket and a JPEG share image. It deliberately does
not invent bookmaker booking codes: those require an authorized provider API adapter.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from io import BytesIO
from typing import Protocol, Sequence


@dataclass(frozen=True, slots=True)
class AnalyzedSelection:
    forecast_id: str
    fixture_id: str
    competition: str
    home_team: str
    away_team: str
    kickoff_at: datetime
    market_id: str
    market_label: str
    selection: str
    decimal_odds: float | None
    analyzed_at: datetime
    valid_until: datetime
    source_status: str = "verified"

    def __post_init__(self) -> None:
        for field in ("forecast_id", "fixture_id", "competition", "home_team",
                      "away_team", "market_id", "market_label", "selection"):
            if not getattr(self, field).strip():
                raise ValueError(f"{field} must be non-empty")
        for field in ("kickoff_at", "analyzed_at", "valid_until"):
            value = getattr(self, field)
            if value.tzinfo is None or value.utcoffset() is None:
                raise ValueError(f"{field} must be timezone-aware")
        if self.valid_until <= self.analyzed_at:
            raise ValueError("valid_until must be later than analyzed_at")
        if self.decimal_odds is not None and (
            isinstance(self.decimal_odds, bool) or self.decimal_odds <= 1
        ):
            raise ValueError("decimal_odds must be greater than 1 when supplied")
        if self.source_status != "verified":
            raise ValueError("only verified analyzed selections can be added to a slip")


@dataclass(frozen=True, slots=True)
class SelectionSlip:
    slip_id: str
    owner_user_id: str
    selections: tuple[AnalyzedSelection, ...]
    created_at: datetime

    def __post_init__(self) -> None:
        if not self.slip_id.strip() or not self.owner_user_id.strip():
            raise ValueError("slip_id and owner_user_id must be non-empty")
        if self.created_at.tzinfo is None or self.created_at.utcoffset() is None:
            raise ValueError("created_at must be timezone-aware")
        if not self.selections:
            raise ValueError("a slip must contain at least one selection")
        if len({s.forecast_id for s in self.selections}) != len(self.selections):
            raise ValueError("duplicate forecast selection")
        if len({s.fixture_id for s in self.selections}) != len(self.selections):
            raise ValueError("only one selection per fixture is allowed in this version")

    @property
    def combined_decimal_odds(self) -> float | None:
        result = 1.0
        for selection in self.selections:
            if selection.decimal_odds is None:
                return None
            result *= selection.decimal_odds
        return round(result, 4)


def validate_slip_for_export(
    slip: SelectionSlip, *, now: datetime | None = None
) -> tuple[str, ...]:
    """Return reasons a slip must not be exported as a current recommendation."""
    instant = now or datetime.now(timezone.utc)
    if instant.tzinfo is None or instant.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    reasons: list[str] = []
    for item in slip.selections:
        if item.valid_until <= instant:
            reasons.append(f"forecast_expired:{item.forecast_id}")
        if item.kickoff_at <= instant:
            reasons.append(f"fixture_started_or_finished:{item.fixture_id}")
    return tuple(reasons)


class BookingCodeProvider(Protocol):
    provider_id: str

    def create_booking_code(self, slip: SelectionSlip) -> str: ...


class BookingCodeUnavailable(RuntimeError):
    """Raised when no officially authorized booking-code API is configured."""


class SportyBetBookingCodeService:
    """Fail-closed placeholder until SportyBet supplies an approved API contract."""

    provider_id = "sportybet"

    def __init__(self, provider: BookingCodeProvider | None = None) -> None:
        self._provider = provider

    def create(self, slip: SelectionSlip) -> str:
        if self._provider is None:
            raise BookingCodeUnavailable(
                "SportyBet booking-code API is not connected or authorized; "
                "export the slip image instead."
            )
        if getattr(self._provider, "provider_id", None) != self.provider_id:
            raise BookingCodeUnavailable("configured provider is not SportyBet")
        code = self._provider.create_booking_code(slip)
        if not isinstance(code, str) or not code.strip():
            raise BookingCodeUnavailable("provider returned an empty booking code")
        return code.strip()


def render_slip_jpeg(
    slip: SelectionSlip, *, now: datetime | None = None, quality: int = 90
) -> bytes:
    """Render a clean 1080px-wide shareable ticket JPEG using Pillow."""
    reasons = validate_slip_for_export(slip, now=now)
    if reasons:
        raise ValueError("slip contains stale selections: " + ",".join(reasons))
    if not 1 <= quality <= 95:
        raise ValueError("quality must be between 1 and 95")

    try:
        from PIL import Image, ImageDraw, ImageFont
    except ImportError as exc:
        raise RuntimeError("JPEG export requires the Pillow image extra") from exc

    width = 1080
    margin = 64
    row_height = 176
    height = 360 + row_height * len(slip.selections) + 190
    image = Image.new("RGB", (width, height), "#f3f5f8")
    draw = ImageDraw.Draw(image)
    regular = ImageFont.load_default(size=30)
    small = ImageFont.load_default(size=24)
    heading = ImageFont.load_default(size=48)
    draw.rounded_rectangle((28, 28, width - 28, height - 28), radius=28, fill="white")
    draw.rounded_rectangle((28, 28, width - 28, 250), radius=28, fill="#111827")
    draw.text((margin, 64), "OMEGAPLUS", font=heading, fill="white")
    draw.text((margin, 132), "MULTI-SELECTION SLIP", font=regular, fill="#d1d5db")
    draw.text((margin, 292), f"Slip: {slip.slip_id}", font=small, fill="#6b7280")

    y = 350
    for index, item in enumerate(slip.selections, start=1):
        draw.rounded_rectangle((margin - 12, y, width - margin + 12, y + 148),
                               radius=18, fill="#f8fafc", outline="#e5e7eb", width=2)
        draw.text((margin + 12, y + 16), f"{index}. {item.home_team} vs {item.away_team}",
                  font=regular, fill="#111827")
        draw.text((margin + 12, y + 62), f"{item.competition}  |  {item.market_label}",
                  font=small, fill="#4b5563")
        draw.text((margin + 12, y + 102), item.selection, font=small, fill="#111827")
        if item.decimal_odds is not None:
            odds_text = f"Odds: {item.decimal_odds:.2f}"
            box = draw.textbbox((0, 0), odds_text, font=small)
            draw.text((width - margin - (box[2] - box[0]), y + 104),
                      odds_text, font=small, fill="#111827")
        y += row_height

    draw.line((margin, y + 6, width - margin, y + 6), fill="#d1d5db", width=2)
    draw.text((margin, y + 38), f"Selections: {len(slip.selections)}",
              font=regular, fill="#111827")
    combined = slip.combined_decimal_odds
    combined_text = "Combined odds: not available" if combined is None else f"Combined odds: {combined:.2f}"
    draw.text((margin, y + 88), combined_text, font=regular, fill="#111827")
    draw.text((margin, y + 142), "Forecast ticket only — not a bookmaker booking code.",
              font=small, fill="#6b7280")

    output = BytesIO()
    image.save(output, format="JPEG", quality=quality, optimize=True)
    return output.getvalue()

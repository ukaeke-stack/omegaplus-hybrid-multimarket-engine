"""Deterministic score-based settlement adapters for supported football markets.

Only full-time and first-half score outcomes are settled here. Half-goal lines
avoid pushes; all other payout structures are explicitly rejected.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Sequence

from omegaplus_engine.data.market_odds import MarketQuote
from omegaplus_engine.evaluation.market_evaluation import SettledMarketOutcome


@dataclass(frozen=True, slots=True)
class MatchScoreResult:
    match_id: str
    full_time_home_goals: int
    full_time_away_goals: int
    first_half_home_goals: int
    first_half_away_goals: int
    settled_at_utc: datetime
    settlement_source: str
    settlement_record_id: str

    def __post_init__(self) -> None:
        if not isinstance(self.match_id, str) or not self.match_id.strip():
            raise ValueError("match_id must be a non-empty string")
        for name in (
            "full_time_home_goals", "full_time_away_goals",
            "first_half_home_goals", "first_half_away_goals",
        ):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError(f"{name} must be a non-negative integer")
        if not isinstance(self.settled_at_utc, datetime) or self.settled_at_utc.tzinfo is None or self.settled_at_utc.utcoffset() is None:
            raise ValueError("settled_at_utc must be timezone-aware")
        if self.first_half_home_goals > self.full_time_home_goals or self.first_half_away_goals > self.full_time_away_goals:
            raise ValueError("first-half goals cannot exceed full-time goals for either team")
        if not isinstance(self.settlement_source, str) or not self.settlement_source.strip():
            raise ValueError("settlement_source must be non-empty")
        if not isinstance(self.settlement_record_id, str) or not self.settlement_record_id.strip():
            raise ValueError("settlement_record_id must be non-empty")


def _period_score(result: MatchScoreResult, period: str) -> tuple[int, int]:
    if period == "full_time":
        return result.full_time_home_goals, result.full_time_away_goals
    if period == "first_half":
        return result.first_half_home_goals, result.first_half_away_goals
    raise ValueError("score-based settlement supports only full_time and first_half periods")


def _half_goal_line(line: Decimal | None) -> Decimal:
    if not isinstance(line, Decimal) or not line.is_finite():
        raise ValueError("this market requires a finite Decimal half-goal line")
    if line * 2 != (line * 2).to_integral_value() or line % 1 != Decimal("0.5"):
        raise ValueError("only half-goal lines are supported; integer lines can push")
    return line


def _winning_selection(
    market: str, selection_ids: set[str], home: int, away: int,
    line: Decimal | None, period: str,
) -> str:
    if market in {"match_result_1x2", "half_time_result"}:
        expected_period = "full_time" if market == "match_result_1x2" else "first_half"
        if period != expected_period or line is not None:
            raise ValueError(f"{market} requires period={expected_period} and no line")
        expected = {"home", "draw", "away"}
        if selection_ids != expected:
            raise ValueError(f"{market} requires selections home, draw, away")
        return "home" if home > away else "away" if away > home else "draw"

    if market == "double_chance":
        if period != "full_time" or line is not None:
            raise ValueError("double_chance requires full_time and no line")
        expected = {"home_or_draw", "home_or_away", "draw_or_away"}
        if selection_ids != expected:
            raise ValueError("double_chance requires home_or_draw, home_or_away, draw_or_away")
        return "home_or_draw" if home > away else "draw_or_away" if away > home else "home_or_away"

    total_match = re.fullmatch(r"over_(0|1|2|3|4)_5", market)
    if total_match:
        if period != "full_time" or selection_ids != {"over", "under"}:
            raise ValueError(f"{market} requires a full_time over/under quote book")
        threshold = _half_goal_line(line)
        catalogue_line = Decimal(f"{total_match.group(1)}.5")
        if threshold != catalogue_line:
            raise ValueError(
                f"{market} is the catalogue contract for line {catalogue_line}, not {threshold}"
            )
        return "over" if Decimal(home + away) > threshold else "under"

    if market == "over_under_goals":
        raise ValueError("generic over_under_goals is not a catalogue market ID; use over_X_5")

    if market == "both_teams_to_score":
        if period != "full_time" or line is not None or selection_ids != {"yes", "no"}:
            raise ValueError("both_teams_to_score requires full_time yes/no selections and no line")
        return "yes" if home > 0 and away > 0 else "no"

    team_total_match = re.fullmatch(r"(home|away)_team_over_(0|1|2)_5", market)
    if team_total_match:
        if period != "full_time" or selection_ids != {"over", "under"}:
            raise ValueError(f"{market} requires exactly over and under selections")
        threshold = _half_goal_line(line)
        catalogue_line = Decimal(f"{team_total_match.group(2)}.5")
        if threshold != catalogue_line:
            raise ValueError(
                f"{market} is the catalogue contract for line {catalogue_line}, "
                f"not {threshold}"
            )
        team_goals = home if team_total_match.group(1) == "home" else away
        return "over" if Decimal(team_goals) > threshold else "under"

    if market in {"home_team_total_goals", "away_team_total_goals"}:
        raise ValueError(
            "generic team-total market IDs are not catalogue contracts; "
            "use the line-specific home_team_over_X_5 or away_team_over_X_5 ID"
        )

    if market == "team_total_goals":
        raise ValueError(
            "team_total_goals cannot be settled as one market; "
            "use separate home-team and away-team line-specific contracts"
        )

    if market == "correct_score":
        if period != "full_time" or line is not None or "other" not in selection_ids:
            raise ValueError("correct_score requires explicit score selections, an other bucket, and no line")
        score_selections = selection_ids - {"other"}
        if not score_selections:
            raise ValueError("correct_score requires at least one explicit score selection")
        for selection in score_selections:
            if not re.fullmatch(r"\d+-\d+", selection):
                raise ValueError("correct_score selections must use home-away notation, e.g. 2-1")
        winning = f"{home}-{away}"
        return winning if winning in score_selections else "other"

    raise ValueError(f"unsupported score-based market: {market!r}")


def settle_score_based_market(
    quotes: Sequence[MarketQuote],
    result: MatchScoreResult,
) -> SettledMarketOutcome:
    """Settle one complete two-or-more outcome market from a verified score.

    The supplied quote snapshot defines exact market identity and selection
    universe. All selections must be quoted at one timestamp by one bookmaker.
    """
    rows = tuple(quotes)
    if len(rows) < 2:
        raise ValueError("at least two selections are required")
    first = rows[0]
    if first.quote_phase == "in_play":
        raise ValueError("in-play snapshots cannot be settled by this pre-match adapter")
    if any(q.match_id != result.match_id for q in rows):
        raise ValueError("quote and result fixture IDs must match")
    identity = (
        first.match_id, first.source, first.bookmaker, first.market,
        first.period, first.line, first.quote_phase, first.quoted_at_utc,
    )
    if any((
        q.match_id, q.source, q.bookmaker, q.market, q.period,
        q.line, q.quote_phase, q.quoted_at_utc,
    ) != identity for q in rows):
        raise ValueError("all quotes must belong to one exact snapshot")
    if first.quoted_at_utc > result.settled_at_utc:
        raise ValueError("settlement timestamp cannot precede the quote snapshot")
    selections = [q.selection for q in rows]
    if len(selections) != len(set(selections)):
        raise ValueError("duplicate quote selections are not allowed")
    home, away = _period_score(result, first.period)
    winner = _winning_selection(first.market, set(selections), home, away, first.line, first.period)
    return SettledMarketOutcome(
        match_id=result.match_id,
        quote_source=first.source,
        bookmaker=first.bookmaker,
        market=first.market,
        period=first.period,
        line=first.line,
        quote_phase=first.quote_phase,
        quoted_at_utc=first.quoted_at_utc,
        settled_at_utc=result.settled_at_utc,
        settlement_source=result.settlement_source,
        settlement_record_id=result.settlement_record_id,
        winning_selection=winner,
        settlement_type="win_loss",
    )

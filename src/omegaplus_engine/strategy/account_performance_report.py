"""Account-scoped performance aggregation over published Over 2.5 forecasts.

This report is deliberately separate from shared shadow/champion evaluation.
Daily buckets use the Nigeria calendar day (Africa/Lagos) of settlement time;
they are not fixture kickoff-day buckets.
"""
from __future__ import annotations

from datetime import datetime
from hashlib import sha256
import json
from typing import Any
from zoneinfo import ZoneInfo

_NIGERIA = ZoneInfo("Africa/Lagos")


def _required(value: str, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a non-empty string")
    return value.strip()


def _aware_utc(value: str, name: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a non-empty ISO-8601 timestamp")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"{name} must be an ISO-8601 timestamp") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{name} must include a timezone")
    return parsed


def _stats(wins: int, losses: int) -> dict[str, Any]:
    settled = wins + losses
    return {
        "settled_count": settled,
        "wins": wins,
        "losses": losses,
        "accuracy": wins / settled if settled else None,
        "accuracy_pct": (wins / settled * 100) if settled else None,
    }


class AccountPerformanceReportService:
    """Build deterministic, tenant-scoped daily and cumulative settlement reports."""

    def __init__(self, ledger: object) -> None:
        if not callable(getattr(ledger, "list_forecasts_page_for_account", None)):
            raise ValueError("ledger must expose list_forecasts_page_for_account")
        if not callable(getattr(ledger, "list_verified_settlements_for_account", None)):
            raise ValueError("ledger must expose list_verified_settlements_for_account")
        self.ledger = ledger

    def build(
        self,
        account_id: str,
        market_id: str = "over_2_5",
        candidate_id: str = "champion",
        *,
        page_size: int = 100,
    ) -> dict[str, Any]:
        account = _required(account_id, "account_id")
        market = _required(market_id, "market_id")
        candidate = _required(candidate_id, "candidate_id")
        if market != "over_2_5":
            raise ValueError("account publication performance currently supports Over 2.5 only")
        if isinstance(page_size, bool) or not isinstance(page_size, int) or not 1 <= page_size <= 100:
            raise ValueError("page_size must be an integer between 1 and 100")

        forecasts: list[dict[str, Any]] = []
        cursor = None
        while True:
            page = self.ledger.list_forecasts_page_for_account(
                account, market, candidate, limit=page_size, cursor=cursor
            )
            if not isinstance(page, dict) or not isinstance(page.get("items"), list):
                raise ValueError("account forecast ledger returned a malformed page")
            forecasts.extend(page["items"])
            next_cursor = page.get("next_cursor")
            if next_cursor is None:
                if page.get("has_more") is True:
                    raise ValueError("account forecast ledger omitted a required next cursor")
                break
            if not isinstance(next_cursor, str) or not next_cursor or next_cursor == cursor:
                raise ValueError("account forecast ledger returned an invalid pagination cursor")
            cursor = next_cursor

        forecast_ids: set[str] = set()
        for row in forecasts:
            if not isinstance(row, dict):
                raise ValueError("published forecast rows must be objects")
            forecast_id = row.get("forecast_id")
            if not isinstance(forecast_id, str) or not forecast_id:
                raise ValueError("published forecast is missing its forecast_id")
            if forecast_id in forecast_ids:
                raise ValueError("account report contains duplicate forecast identities")
            forecast_ids.add(forecast_id)

        settlements = self.ledger.list_verified_settlements_for_account(
            account, market, candidate
        )
        settled_by_forecast: dict[str, dict[str, Any]] = {}
        for row in settlements:
            if not isinstance(row, dict):
                raise ValueError("settlement audit rows must be objects")
            forecast_id = row.get("forecast_id")
            outcome = row.get("outcome")
            if forecast_id not in forecast_ids:
                raise ValueError("settlement audit row does not belong to the requested forecast cohort")
            if forecast_id in settled_by_forecast:
                raise ValueError("forecast has duplicate settlement audit rows")
            if isinstance(outcome, bool) or outcome not in (0, 1):
                raise ValueError("settlement outcome must be binary")
            settled_by_forecast[forecast_id] = row

        daily: dict[str, dict[str, int]] = {}
        for forecast_id, settlement in settled_by_forecast.items():
            settled_at = _aware_utc(settlement.get("settled_at_utc"), "settled_at_utc")
            day = settled_at.astimezone(_NIGERIA).date().isoformat()
            bucket = daily.setdefault(day, {"wins": 0, "losses": 0})
            bucket["wins" if settlement["outcome"] == 1 else "losses"] += 1

        cumulative_wins = 0
        cumulative_losses = 0
        daily_rows = []
        for day in sorted(daily):
            wins = daily[day]["wins"]
            losses = daily[day]["losses"]
            cumulative_wins += wins
            cumulative_losses += losses
            daily_rows.append({
                "settlement_day_wat": day,
                **_stats(wins, losses),
                "cumulative": _stats(cumulative_wins, cumulative_losses),
            })

        wins = sum(1 for row in settled_by_forecast.values() if row["outcome"] == 1)
        losses = len(settled_by_forecast) - wins
        total = len(forecasts)
        report: dict[str, Any] = {
            "schema_version": "omegaplus.account-performance-report.v1",
            "report_scope": "account_owned_publications",
            "account_id": account,
            "market_id": market,
            "candidate_id": candidate,
            "daily_date_basis": "settled_at_utc converted to Africa/Lagos calendar date",
            "forecast_count": total,
            "settled_count": len(settled_by_forecast),
            "pending_count": total - len(settled_by_forecast),
            "overall": _stats(wins, losses),
            "daily": daily_rows,
            "settlement_evidence": [
                {
                    "settlement_id": row["settlement_id"],
                    "forecast_id": row["forecast_id"],
                    "home_goals": row["home_goals"],
                    "away_goals": row["away_goals"],
                    "outcome": row["outcome"],
                    "source_provenance": row["source_provenance"],
                    "settled_at_utc": row["settled_at_utc"],
                    "retrieved_at_utc": row["retrieved_at_utc"],
                }
                for row in sorted(
                    settled_by_forecast.values(),
                    key=lambda item: (item["settled_at_utc"], item["settlement_id"]),
                )
            ],
            "probability_metrics": None,
            "probability_metrics_unavailable_reason": (
                "Published forecast payloads do not define a canonical calibrated probability field; "
                "Brier score, log loss, and calibration error are therefore not computed."
            ),
            "settlement_trust_boundary": (
                "Rows are account-scoped settlement audit records. Provider authenticity and full-time "
                "status must be established by the upstream trusted results adapter; this report does "
                "not independently verify either."
            ),
        }
        canonical = json.dumps(report, sort_keys=True, separators=(",", ":"), allow_nan=False)
        report["report_fingerprint"] = "sha256:" + sha256(canonical.encode("utf-8")).hexdigest()
        report["report_id"] = report["report_fingerprint"]
        return report

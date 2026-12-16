"""Read model for daily and cumulative published-pick performance."""
from __future__ import annotations

from datetime import date

from omegaplus_engine.reporting.performance_ledger import PredictionPerformanceLedger


class PerformanceSnapshotService:
    """Build a consistent summary from immutable ledger records."""

    def __init__(self, ledger: PredictionPerformanceLedger) -> None:
        if not isinstance(ledger, PredictionPerformanceLedger):
            raise TypeError("ledger must be a PredictionPerformanceLedger")
        self._ledger = ledger

    def for_report(self, report_id: str) -> dict:
        """Return report history plus its daily and cumulative settlement stats."""
        history = self._ledger.report_history(report_id)
        report_date = history["report_date_wat"]
        return self.for_date(report_date, report_history=history)

    def for_date(self, report_date_wat: str, *, report_history: dict | None = None) -> dict:
        """Return WAT-day and cumulative-through-day accuracy from the same ledger."""
        try:
            parsed = date.fromisoformat(report_date_wat)
        except (TypeError, ValueError) as exc:
            raise ValueError("report_date_wat must be an ISO calendar date") from exc
        if parsed.isoformat() != report_date_wat:
            raise ValueError("report_date_wat must use canonical YYYY-MM-DD format")
        daily = self._ledger.performance(report_date_wat=report_date_wat)
        cumulative = self._ledger.performance(through_date_wat=report_date_wat)
        return {
            "report_date_wat": report_date_wat,
            "timezone": "Africa/Lagos",
            "daily": daily,
            "cumulative": cumulative,
            "report_history": report_history,
            "accuracy_definition": "wins / (wins + losses); pending excluded; void reported separately",
            "status": "ledger_derived",
        }

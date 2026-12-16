"""Reproducible, window-scoped reports over immutable shadow forecasts.

This is a domain service, not an HTTP endpoint or an authenticated account API.
"""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import math
from typing import Any


def _utc(value: datetime, name: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name} must be timezone-aware")
    return value.astimezone(timezone.utc)


def _iso(value: datetime) -> str:
    return value.isoformat(timespec="microseconds").replace("+00:00", "Z")


def _fingerprint(payload: dict[str, Any]) -> str:
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return "sha256:" + hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _metrics(probabilities: list[float], outcomes: list[int]) -> dict[str, float]:
    if not probabilities or len(probabilities) != len(outcomes):
        raise ValueError("metrics require paired non-empty probabilities and outcomes")
    eps = 1e-15
    n = len(outcomes)
    brier = sum((p - y) ** 2 for p, y in zip(probabilities, outcomes)) / n
    log_loss = -sum(
        y * math.log(max(p, eps)) + (1 - y) * math.log(max(1 - p, eps))
        for p, y in zip(probabilities, outcomes)
    ) / n
    bins: list[list[tuple[float, int]]] = [[] for _ in range(10)]
    for probability, outcome in zip(probabilities, outcomes):
        bins[min(int(probability * 10), 9)].append((probability, outcome))
    ece = 0.0
    mce = 0.0
    for group in bins:
        if not group:
            continue
        error = abs(
            sum(p for p, _ in group) / len(group)
            - sum(y for _, y in group) / len(group)
        )
        ece += len(group) / n * error
        mce = max(mce, error)
    return {
        "brier_score": brier,
        "log_loss": log_loss,
        "expected_calibration_error": ece,
        "maximum_calibration_error": mce,
    }


class ShadowPerformanceReportService:
    """Build immutable, deterministic candidate-vs-benchmark window reports."""

    def __init__(self, ledger: object) -> None:
        if not callable(getattr(ledger, "list_forecasts_page", None)):
            raise ValueError("ledger must expose list_forecasts_page")
        if not callable(getattr(ledger, "list_settlements", None)):
            raise ValueError("ledger must expose list_settlements")
        self.ledger = ledger

    def build(
        self,
        market_id: str,
        candidate_id: str,
        *,
        window_start_utc: datetime,
        window_end_utc: datetime,
        minimum_samples: int = 100,
        page_size: int = 100,
    ) -> dict[str, Any]:
        for name, value in (("market_id", market_id), ("candidate_id", candidate_id)):
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{name} must be non-empty")
        if isinstance(minimum_samples, bool) or not isinstance(minimum_samples, int) or minimum_samples < 1:
            raise ValueError("minimum_samples must be a positive integer")
        if isinstance(page_size, bool) or not isinstance(page_size, int) or not 1 <= page_size <= 100:
            raise ValueError("page_size must be between 1 and 100")
        start = _utc(window_start_utc, "window_start_utc")
        end = _utc(window_end_utc, "window_end_utc")
        if end <= start:
            raise ValueError("report window must have positive duration")

        forecasts: list[dict[str, Any]] = []
        cursor = None
        while True:
            page = self.ledger.list_forecasts_page(
                market_id.strip(), candidate_id.strip(), limit=page_size, cursor=cursor
            )
            forecasts.extend(page["items"])
            cursor = page["next_cursor"]
            if cursor is None:
                break
        selected = [
            row for row in forecasts
            if start <= datetime.fromisoformat(row["kickoff_utc"].replace("Z", "+00:00")) < end
        ]
        settlements = self.ledger.list_settlements(market_id.strip(), candidate_id.strip())
        settlement_by_id = {row["match_id"]: row for row in settlements}
        settled = [row for row in selected if row["match_id"] in settlement_by_id]
        if len({row["match_id"] for row in settled}) != len(settled):
            raise ValueError("report cohort contains duplicate settled fixture identities")

        benchmark_ids = {row["benchmark_id"] for row in selected}
        candidate_artifacts = {row["candidate_artifact_fingerprint"] for row in selected}
        benchmark_artifacts = {row["benchmark_artifact_fingerprint"] for row in selected}
        research_fingerprints = {row["research_dataset_fingerprint"] for row in selected}
        if any(len(values) > 1 for values in (
            benchmark_ids, candidate_artifacts, benchmark_artifacts, research_fingerprints
        )):
            raise ValueError("report window mixes incompatible candidate, benchmark or research identities")

        outcomes = [int(settlement_by_id[row["match_id"]]["outcome"]) for row in settled]
        candidate_probs = [float(row["candidate_probability"]) for row in settled]
        benchmark_probs = [float(row["benchmark_probability"]) for row in settled]
        enough = len(settled) >= minimum_samples
        candidate_metrics = _metrics(candidate_probs, outcomes) if enough else None
        benchmark_metrics = _metrics(benchmark_probs, outcomes) if enough else None
        payload: dict[str, Any] = {
            "schema_version": "omegaplus.performance-report.v1",
            "status": "ready" if enough else "insufficient_sample",
            "market_id": market_id.strip(),
            "candidate_id": candidate_id.strip(),
            "benchmark_id": next(iter(benchmark_ids)) if len(benchmark_ids) == 1 else None,
            "candidate_artifact_fingerprint": next(iter(candidate_artifacts)) if len(candidate_artifacts) == 1 else None,
            "benchmark_artifact_fingerprint": next(iter(benchmark_artifacts)) if len(benchmark_artifacts) == 1 else None,
            "research_dataset_fingerprint": next(iter(research_fingerprints)) if len(research_fingerprints) == 1 else None,
            "window_start_utc": _iso(start),
            "window_end_utc": _iso(end),
            "forecast_count": len(selected),
            "settled_count": len(settled),
            "pending_count": len(selected) - len(settled),
            "coverage": len(settled) / len(selected) if selected else None,
            "minimum_samples": minimum_samples,
            "candidate_metrics": candidate_metrics,
            "benchmark_metrics": benchmark_metrics,
            "metric_deltas_candidate_minus_benchmark": (
                {key: candidate_metrics[key] - benchmark_metrics[key] for key in candidate_metrics}
                if enough else None
            ),
            "settlement_evidence": [
                {
                    "match_id": row["match_id"],
                    "outcome": settlement_by_id[row["match_id"]]["outcome"],
                    "source_provenance": settlement_by_id[row["match_id"]]["source_provenance"],
                    "settled_at_utc": settlement_by_id[row["match_id"]]["settled_at_utc"],
                    "retrieved_at_utc": settlement_by_id[row["match_id"]]["retrieved_at_utc"],
                    "settlement_fingerprint": settlement_by_id[row["match_id"]]["settlement_fingerprint"],
                }
                for row in settled
            ],
        }
        payload["report_fingerprint"] = _fingerprint(payload)
        payload["report_id"] = payload["report_fingerprint"]
        return payload

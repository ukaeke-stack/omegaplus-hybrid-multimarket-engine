"""Comparable multi-market scoring for frozen, chronologically generated forecasts."""
from __future__ import annotations

import argparse
import csv
import json
import math
import sys
from collections import defaultdict
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from omegaplus_engine.evaluation.metrics import (
    binary_probability_metrics,
    multiclass_probability_metrics,
)


@dataclass(frozen=True, slots=True)
class ForecastRow:
    model: str
    match_id: str
    market: str
    outcome: str
    probabilities: dict[str, float]


def _parse_probabilities(raw: str, line: int) -> dict[str, float]:
    try:
        value = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError(f"line {line}: probabilities_json must be valid JSON") from exc
    if not isinstance(value, dict) or len(value) < 2:
        raise ValueError(f"line {line}: probabilities_json must be an object with at least two classes")
    result: dict[str, float] = {}
    for label, probability in value.items():
        if not isinstance(label, str) or not label:
            raise ValueError(f"line {line}: probability class labels must be non-empty strings")
        if isinstance(probability, bool) or not isinstance(probability, (int, float)):
            raise ValueError(f"line {line}: probabilities must be numeric")
        number = float(probability)
        if not math.isfinite(number) or not 0 <= number <= 1:
            raise ValueError(f"line {line}: probabilities must be finite values in [0, 1]")
        result[label] = number
    if not math.isclose(sum(result.values()), 1.0, rel_tol=0.0, abs_tol=1e-6):
        raise ValueError(f"line {line}: probabilities must sum to one")
    return result


def read_forecasts(path: str | Path) -> tuple[ForecastRow, ...]:
    required = ("model", "match_id", "market", "outcome", "probabilities_json")
    rows: list[ForecastRow] = []
    seen: set[tuple[str, str, str]] = set()
    with Path(path).open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if tuple(reader.fieldnames or ()) != required:
            raise ValueError("forecast CSV header must be model,match_id,market,outcome,probabilities_json")
        for line, raw in enumerate(reader, start=2):
            model, match_id, market, outcome = (
                (raw.get(key) or "").strip() for key in required[:4]
            )
            if not all((model, match_id, market, outcome)):
                raise ValueError(f"line {line}: model, match_id, market and outcome are required")
            key = (model, match_id, market)
            if key in seen:
                raise ValueError(f"line {line}: duplicate model/match_id/market forecast")
            seen.add(key)
            probabilities = _parse_probabilities(raw.get("probabilities_json") or "", line)
            if outcome not in probabilities:
                raise ValueError(f"line {line}: outcome is absent from probability classes")
            rows.append(ForecastRow(model, match_id, market, outcome, probabilities))
    if not rows:
        raise ValueError("forecast file contains no rows")
    return tuple(rows)


def evaluate_comparable_forecasts(rows: tuple[ForecastRow, ...]) -> dict[str, Any]:
    """Score each market/model only on fixtures forecast by every model."""
    grouped: dict[str, dict[str, dict[str, ForecastRow]]] = defaultdict(lambda: defaultdict(dict))
    for row in rows:
        grouped[row.market][row.model][row.match_id] = row

    report: dict[str, Any] = {
        "diagnostic_only": True,
        "comparison_rule": "Each model is scored on the intersection of fixture IDs available for every model in that market.",
        "markets": {},
    }
    for market, models in sorted(grouped.items()):
        model_names = sorted(models)
        common_ids = set.intersection(*(set(models[name]) for name in model_names))
        market_report: dict[str, Any] = {
            "models": {},
            "common_fixture_count": len(common_ids),
            "model_fixture_counts": {name: len(models[name]) for name in model_names},
            "excluded_non_common_forecasts": sum(len(models[name]) - len(common_ids) for name in model_names),
        }
        if not common_ids:
            market_report["status"] = "not_comparable_no_common_fixtures"
            report["markets"][market] = market_report
            continue

        ordered_ids = sorted(common_ids)
        reference = models[model_names[0]]
        labels = tuple(reference[ordered_ids[0]].probabilities)
        if len(labels) != len(set(labels)):
            raise ValueError(f"market {market!r} contains duplicate class labels")
        for model in model_names:
            selected = [models[model][match_id] for match_id in ordered_ids]
            for row in selected:
                if tuple(row.probabilities) != labels:
                    raise ValueError(f"market {market!r}: inconsistent class order for model {model!r}")
            outcomes = [row.outcome for row in selected]
            probability_rows = [row.probabilities for row in selected]
            if len(labels) == 2:
                positive = labels[-1]
                metrics = binary_probability_metrics(
                    [int(outcome == positive) for outcome in outcomes],
                    [probabilities[positive] for probabilities in probability_rows],
                )
                metrics["positive_class"] = positive
            else:
                metrics = multiclass_probability_metrics(
                    outcomes, probability_rows, labels=labels,
                )
            market_report["models"][model] = {
                "scored_fixture_count": len(selected),
                "metrics": metrics,
            }
        market_report["status"] = "scored"
        market_report["class_labels"] = list(labels)
        report["markets"][market] = market_report
    report["forecast_row_count"] = len(rows)
    report["model_count"] = len({row.model for row in rows})
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="omegaplus-backtest-multimarket",
        description="Score frozen multi-market forecasts on identical fixture sets.",
    )
    parser.add_argument("--forecasts", required=True, help="CSV of frozen forecasts and probability vectors")
    parser.add_argument("--output", required=True, help="JSON report destination")
    args = parser.parse_args(argv)
    try:
        report = evaluate_comparable_forecasts(read_forecasts(args.forecasts))
        destination = Path(args.output)
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(json.dumps(report, indent=2, sort_keys=True) + "\\n", encoding="utf-8")
    except (OSError, ValueError) as exc:
        print(f"Multi-market backtest failed: {exc}", file=sys.stderr)
        return 2
    print(f"Evaluated {report['forecast_row_count']} forecast rows across {report['model_count']} models.")
    print(f"Markets reported: {len(report['markets'])}")
    print(f"Report: {destination}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

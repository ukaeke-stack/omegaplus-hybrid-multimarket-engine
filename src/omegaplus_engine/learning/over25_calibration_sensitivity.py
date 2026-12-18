"""Binning-sensitivity diagnostics for Over 2.5 calibration reports.

The evaluator reruns the existing fixed-width calibration report at several
predeclared bin counts. Brier score is bin-independent; ECE and grouped
decomposition depend on binning. This report is diagnostic and cannot approve
a model or validate holdout custody.
"""
from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Mapping, Sequence

from .over25_calibration import evaluate_over25_calibration


def _canonical(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False, allow_nan=False)


def evaluate_over25_calibration_bin_sensitivity(
    rows: Sequence[Mapping],
    *,
    bin_counts: Sequence[int] = (5, 10, 15),
    minimum_sample_size: int = 100,
) -> dict[str, object]:
    """Compare calibration metrics across multiple fixed-width bin counts."""
    if not isinstance(bin_counts, Sequence) or isinstance(bin_counts, (str, bytes)):
        raise ValueError("bin_counts must be a sequence of integers")
    counts = list(bin_counts)
    if len(counts) < 2:
        raise ValueError("at least two bin counts are required")
    if any(isinstance(value, bool) or not isinstance(value, int) or not 2 <= value <= 20
           for value in counts):
        raise ValueError("each bin count must be an integer from 2 through 20")
    if len(set(counts)) != len(counts):
        raise ValueError("bin_counts must not contain duplicates")

    reports = [
        evaluate_over25_calibration(
            rows, minimum_sample_size=minimum_sample_size, bin_count=count
        )
        for count in counts
    ]
    brier_scores = [report["brier_score"] for report in reports]
    eces = [report["expected_calibration_error"] for report in reports]
    max_eces = [report["maximum_calibration_error"] for report in reports]
    grouped_gaps = [
        report["grouped_brier_decomposition"][
            "reliability_minus_resolution_plus_uncertainty"
        ]
        for report in reports
    ]
    result = {
        "report_schema": "omegaplus-over25-calibration-bin-sensitivity-v1",
        "market": "over_2_5_total_match_goals",
        "sample_size": reports[0]["sample_size"],
        "input_fingerprint": reports[0]["input_fingerprint"],
        "bin_count_results": [
            {
                "bin_count": count,
                "expected_calibration_error": report["expected_calibration_error"],
                "maximum_calibration_error": report["maximum_calibration_error"],
                "brier_score": report["brier_score"],
                "grouped_brier_decomposition": report["grouped_brier_decomposition"],
                "non_empty_bin_count": sum(
                    item["count"] > 0 for item in report["reliability_bins"]
                ),
                "smallest_non_empty_bin": min(
                    (item["count"] for item in report["reliability_bins"] if item["count"] > 0),
                    default=0,
                ),
            }
            for count, report in zip(counts, reports)
        ],
        "brier_score_bin_invariant": max(brier_scores) - min(brier_scores) <= 1e-15,
        "ece_range_across_bin_counts": max(eces) - min(eces),
        "maximum_ece_range_across_bin_counts": max(max_eces) - min(max_eces),
        "grouped_decomposition_gap_range": max(grouped_gaps) - min(grouped_gaps),
        "bin_counts": counts,
        "status": "diagnostic_only",
        "holdout_custody_verified": False,
        "source_authenticity_verified": False,
        "forecasting_authorized": False,
        "production_authorized": False,
    }
    result["report_fingerprint"] = hashlib.sha256(
        _canonical(result).encode("utf-8")
    ).hexdigest()
    return result

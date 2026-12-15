"""Run a checksum-pinned, unordered MODEL-11 season-effects analysis.

This is a descriptive research run, not chronological validation or a forecast.
Example:
  python scripts/analyze_model_11_wfd_season_aware.py \\
    --input data/canonical-v2.csv \\
    --source-archive data/wfd-match-results-v1.0.0.zip \\
    --source-release-sha256 <archive-sha256> \\
    --expected-canonical-sha256 <canonical-csv-sha256> \\
    --approved-training-license CC0-1.0 \\
    --output artifacts/model-11-wfd-season-aware-analysis.json
"""
from __future__ import annotations

import argparse
from collections import defaultdict
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import statistics
import time

from scipy.stats import spearmanr

from omegaplus_engine.models.model_11_season_aware import fit_model_11_season_aware
from scripts.train_model_11_wfd_snapshot import load_snapshot


def _correlation(left: dict[str, float], right: dict[str, float]) -> float | None:
    common = sorted(set(left) & set(right))
    if len(common) < 2:
        return None
    value = float(spearmanr([left[key] for key in common], [right[key] for key in common]).statistic)
    return value if value == value else None


def _quantiles(values: list[float]) -> dict[str, float | None]:
    if not values:
        return {"min": None, "p10": None, "median": None, "p90": None, "max": None}
    ordered = sorted(values)

    def percentile(fraction: float) -> float:
        position = (len(ordered) - 1) * fraction
        lower = int(position)
        upper = min(lower + 1, len(ordered) - 1)
        weight = position - lower
        return ordered[lower] * (1.0 - weight) + ordered[upper] * weight

    return {
        "min": ordered[0],
        "p10": percentile(0.10),
        "median": statistics.median(ordered),
        "p90": percentile(0.90),
        "max": ordered[-1],
    }


def analyze(
    records,
    *,
    source_release_sha256: str,
    canonical_snapshot_sha256: str,
    approved_training_licences: list[str],
    minimum_season_rows: int = 20,
    prior_strength_rows: float = 40.0,
    regularization: float = 0.05,
) -> dict:
    by_competition = defaultdict(list)
    for record in records:
        by_competition[record.competition_id].append(record)

    fitted = []
    skipped = []
    started = time.perf_counter()
    for competition_id, competition_rows in sorted(
        by_competition.items(), key=lambda item: (-len(item[1]), item[0])
    ):
        try:
            model = fit_model_11_season_aware(
                records,
                source_release_sha256=source_release_sha256,
                canonical_snapshot_sha256=canonical_snapshot_sha256,
                competition_id=competition_id,
                approved_training_licences=approved_training_licences,
                minimum_season_rows=minimum_season_rows,
                prior_strength_rows=prior_strength_rows,
                regularization=regularization,
            )
        except (ValueError, PermissionError, RuntimeError, ArithmeticError) as exc:
            skipped.append({
                "competition_id": competition_id,
                "candidate_rows": len(competition_rows),
                "reason": str(exc),
            })
            continue

        pooled = model.pooled_model
        for season, effects in sorted(model.season_effects.items()):
            fitted.append({
                "competition_id": competition_id,
                "season": season,
                "training_rows": effects.training_rows,
                "distinct_teams": effects.distinct_teams,
                "shrinkage_weight": effects.shrinkage_weight,
                "fallback_to_competition_baseline": effects.fallback_to_competition_baseline,
                "attack_rank_correlation_vs_pooled": _correlation(pooled.attack, effects.attack),
                "defence_rank_correlation_vs_pooled": _correlation(pooled.defence, effects.defence),
                "source_model_fingerprint": effects.source_model_fingerprint,
            })

    successful = [item for item in fitted if not item["fallback_to_competition_baseline"]]
    attack_correlations = [
        item["attack_rank_correlation_vs_pooled"] for item in successful
        if item["attack_rank_correlation_vs_pooled"] is not None
    ]
    defence_correlations = [
        item["defence_rank_correlation_vs_pooled"] for item in successful
        if item["defence_rank_correlation_vs_pooled"] is not None
    ]
    return {
        "analysis_schema": "model-11-wfd-season-aware-analysis-v1",
        "model": "MODEL-11 experimental season-aware Poisson team effects",
        "created_at_utc": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "source": {
            "dataset": "World Football Database v1.0.0",
            "doi": "10.5281/zenodo.24420784",
            "attribution": "Matt Crawford, World Football Database",
            "declared_dataset_license": "CC BY 4.0",
            "source_release_sha256": source_release_sha256,
            "canonical_snapshot_sha256": canonical_snapshot_sha256,
            "canonical_snapshot_rows": len(records),
            "approved_row_level_training_licences": sorted(approved_training_licences),
        },
        "method": {
            "training_mode": "unordered_historical_snapshot",
            "season_labels_are_categorical": True,
            "season_labels_sorted_or_interpreted_as_chronology": False,
            "regularization": regularization,
            "minimum_season_rows": minimum_season_rows,
            "prior_strength_rows": prior_strength_rows,
            "shrinkage": "n / (n + prior_strength_rows)",
            "rank_correlation_reference": "shrunk season effects compared with pooled competition effects",
        },
        "summary": {
            "competitions_with_pooled_fit": len({item["competition_id"] for item in successful}),
            "competitions_skipped": len(skipped),
            "season_groups_seen": len(fitted),
            "season_groups_fitted": len(successful),
            "season_groups_using_pooled_fallback": len(fitted) - len(successful),
            "season_training_rows": sum(item["training_rows"] for item in fitted),
            "season_rows_with_fit": sum(item["training_rows"] for item in successful),
            "season_group_rows": _quantiles([float(item["training_rows"]) for item in fitted]),
            "shrinkage_weight": _quantiles([float(item["shrinkage_weight"]) for item in successful]),
            "attack_rank_correlation_vs_pooled": _quantiles(attack_correlations),
            "defence_rank_correlation_vs_pooled": _quantiles(defence_correlations),
            "elapsed_seconds": round(time.perf_counter() - started, 3),
        },
        "skipped_competitions": skipped,
        "season_groups": fitted,
        "scientific_status": {
            "strict_wfd_benchmark_eligible_records": 0,
            "result_publication_timestamps_established": False,
            "chronological_validation_performed": False,
            "predictive_accuracy_established": False,
            "forecasting_authorized": False,
            "production_authorized": False,
            "performance_claim_authorized": False,
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True, type=Path)
    parser.add_argument("--source-archive", required=True, type=Path)
    parser.add_argument("--source-release-sha256", required=True)
    parser.add_argument("--expected-canonical-sha256", required=True)
    parser.add_argument("--approved-training-license", action="append", default=[])
    parser.add_argument("--minimum-season-rows", type=int, default=20)
    parser.add_argument("--prior-strength-rows", type=float, default=40.0)
    parser.add_argument("--regularization", type=float, default=0.05)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    if not args.approved_training_license:
        parser.error("at least one --approved-training-license is required")

    source_sha = hashlib.sha256(args.source_archive.read_bytes()).hexdigest()
    if source_sha != args.source_release_sha256.lower():
        raise ValueError("source archive SHA-256 does not match the expected release digest")
    records, canonical_sha, licence_counts = load_snapshot(
        args.input, expected_sha256=args.expected_canonical_sha256
    )
    report = analyze(
        records,
        source_release_sha256=source_sha,
        canonical_snapshot_sha256=canonical_sha,
        approved_training_licences=args.approved_training_license,
        minimum_season_rows=args.minimum_season_rows,
        prior_strength_rows=args.prior_strength_rows,
        regularization=args.regularization,
    )
    report["source"]["row_level_licence_counts"] = licence_counts
    payload = json.dumps(report, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode("utf-8")
    report["report_sha256"] = hashlib.sha256(payload).hexdigest()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2, sort_keys=True, ensure_ascii=False, allow_nan=False) + "\\n", encoding="utf-8")
    print(json.dumps({
        "output": str(args.output),
        "report_sha256": report["report_sha256"],
        **report["summary"],
        "scientific_status": report["scientific_status"],
    }, indent=2))


if __name__ == "__main__":
    main()

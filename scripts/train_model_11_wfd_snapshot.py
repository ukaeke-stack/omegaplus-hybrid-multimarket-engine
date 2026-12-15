"""Train experimental MODEL-11 rates from a checksum-pinned unordered WFD snapshot.

Example:
  python scripts/train_model_11_wfd_snapshot.py \
    --input data/canonical-v2.csv \
    --source-release-sha256 <raw-wfd-archive-sha256> \
    --expected-canonical-sha256 <canonical-csv-sha256> \
    --approved-training-license CC0-1.0 \
    --output artifacts/model-11-wfd-unordered-fit.json

The script never uses dates or publication timestamps for fitting. Its output is
not a chronological benchmark, validated forecast, or production model.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from dataclasses import asdict
from datetime import date, datetime, timezone
import csv
import hashlib
import json
from pathlib import Path
import time

from omegaplus_engine.data.adapters_wfd import WorldFootballDatabaseRecord
from omegaplus_engine.models.model_11_snapshot_training import (
    fit_model_11_unordered_historical_snapshot,
)


def _parse_datetime(value: str) -> datetime | None:
    if not value:
        return None
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("canonical kickoff_utc values must be timezone-aware")
    return parsed


def load_snapshot(path: Path, *, expected_sha256: str) -> tuple[list[WorldFootballDatabaseRecord], str, dict[str, int]]:
    actual_sha256 = hashlib.sha256(path.read_bytes()).hexdigest()
    if actual_sha256 != expected_sha256.lower():
        raise ValueError("canonical snapshot SHA-256 does not match the expected digest")
    records: list[WorldFootballDatabaseRecord] = []
    licence_counts: Counter[str] = Counter()
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        required = {
            "match_id", "competition_id", "competition_name", "country", "season",
            "match_date", "kickoff_utc", "date_precision", "home_team", "away_team",
            "home_goals", "away_goals", "upstream_source", "upstream_source_url",
            "upstream_licence",
        }
        if reader.fieldnames is None or not required.issubset(reader.fieldnames):
            missing = sorted(required - set(reader.fieldnames or []))
            raise ValueError(f"canonical snapshot is missing required columns: {missing}")
        for line, row in enumerate(reader, start=2):
            raw_date = (row.get("match_date") or "").strip()
            records.append(WorldFootballDatabaseRecord(
                match_id=(row.get("match_id") or "").strip(),
                competition_id=(row.get("competition_id") or "").strip(),
                competition_name=(row.get("competition_name") or "").strip(),
                country=(row.get("country") or "").strip(),
                season=(row.get("season") or "").strip(),
                round=(row.get("round") or "").strip() or None,
                match_date=date.fromisoformat(raw_date) if raw_date else None,
                kickoff_utc=_parse_datetime((row.get("kickoff_utc") or "").strip()),
                date_precision=(row.get("date_precision") or "unknown").strip(),
                home_team=(row.get("home_team") or "").strip(),
                away_team=(row.get("away_team") or "").strip(),
                home_goals=int(row["home_goals"]),
                away_goals=int(row["away_goals"]),
                upstream_source=(row.get("upstream_source") or "").strip(),
                upstream_source_url=(row.get("upstream_source_url") or "").strip(),
                upstream_licence=(row.get("upstream_licence") or "").strip(),
                source_row_number=line,
            ))
            licence_counts[records[-1].upstream_licence] += 1
    if not records:
        raise ValueError("canonical snapshot contains no records")
    return records, actual_sha256, dict(sorted(licence_counts.items()))


def train_snapshot(
    records: list[WorldFootballDatabaseRecord],
    *,
    source_release_sha256: str,
    canonical_snapshot_sha256: str,
    approved_training_licences: list[str],
    minimum_rows: int,
    regularization: float,
    max_iterations: int,
    tolerance: float,
) -> dict[str, object]:
    by_competition: dict[str, list[WorldFootballDatabaseRecord]] = defaultdict(list)
    for row in records:
        by_competition[row.competition_id].append(row)
    models = []
    skipped = []
    started = time.perf_counter()
    for competition_id, rows in sorted(
        by_competition.items(), key=lambda item: (-len(item[1]), item[0])
    ):
        teams = {row.home_team.casefold() for row in rows} | {
            row.away_team.casefold() for row in rows
        }
        if len(rows) < minimum_rows or len(teams) < 4:
            skipped.append({
                "competition_id": competition_id,
                "rows": len(rows),
                "teams": len(teams),
                "reason": "minimum_rows_or_teams",
            })
            continue
        try:
            model = fit_model_11_unordered_historical_snapshot(
                rows,
                source_release_sha256=source_release_sha256,
                canonical_snapshot_sha256=canonical_snapshot_sha256,
                competition_id=competition_id,
                approved_training_licences=approved_training_licences,
                regularization=regularization,
                max_iterations=max_iterations,
                tolerance=tolerance,
                minimum_rows=minimum_rows,
            )
        except (ValueError, PermissionError, RuntimeError, ArithmeticError) as exc:
            skipped.append({
                "competition_id": competition_id,
                "rows": len(rows),
                "teams": len(teams),
                "reason": str(exc),
            })
            continue
        models.append(asdict(model))
    training_rows = sum(int(model["training_rows"]) for model in models)
    return {
        "models": models,
        "competitions_fitted": len(models),
        "competitions_skipped": skipped,
        "training_rows": training_rows,
        "fit_seconds": round(time.perf_counter() - started, 3),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True, type=Path)
    parser.add_argument("--source-archive", required=True, type=Path)
    parser.add_argument("--source-release-sha256", required=True)
    parser.add_argument("--expected-canonical-sha256", required=True)
    parser.add_argument("--approved-training-license", action="append", default=[])
    parser.add_argument("--minimum-rows", type=int, default=20)
    parser.add_argument("--regularization", type=float, default=0.05)
    parser.add_argument("--max-iterations", type=int, default=2000)
    parser.add_argument("--tolerance", type=float, default=1e-7)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    if not args.approved_training_license:
        parser.error("at least one --approved-training-license is required")

    archive_sha256 = hashlib.sha256(args.source_archive.read_bytes()).hexdigest()
    if archive_sha256 != args.source_release_sha256.lower():
        raise ValueError("source archive SHA-256 does not match the expected release digest")
    records, canonical_sha256, licence_counts = load_snapshot(
        args.input, expected_sha256=args.expected_canonical_sha256
    )
    fitted = train_snapshot(
        records,
        source_release_sha256=args.source_release_sha256,
        canonical_snapshot_sha256=canonical_sha256,
        approved_training_licences=args.approved_training_license,
        minimum_rows=args.minimum_rows,
        regularization=args.regularization,
        max_iterations=args.max_iterations,
        tolerance=args.tolerance,
    )
    artifact = {
        "artifact_schema": "model-11-unordered-historical-fit-v1",
        "model": "MODEL-11 regularized Poisson team attack/defence",
        "training_mode": "unordered_historical_snapshot",
        "source_dataset": "World Football Database v1.0.0",
        "source_doi": "10.5281/zenodo.24420784",
        "source_attribution": "Matt Crawford, World Football Database; DOI: 10.5281/zenodo.24420784",
        "source_dataset_license": "CC BY 4.0",
        "row_level_training_licence_allowlist": sorted(args.approved_training_license),
        "row_level_licence_counts": licence_counts,
        "source_archive_file": args.source_archive.name,
        "source_archive_sha256": archive_sha256,
        "canonical_snapshot_sha256": canonical_sha256,
        "canonical_snapshot_rows": len(records),
        "training_rows": fitted["training_rows"],
        "competitions_fitted": fitted["competitions_fitted"],
        "competitions_skipped": fitted["competitions_skipped"],
        "date_precision": "dates are retained in source records but not read by the fitting function",
        "result_publication_timestamps_used": False,
        "kickoff_timestamps_used": False,
        "chronology_used": False,
        "benchmark_eligible": False,
        "forecasting_authorized": False,
        "production_authorized": False,
        "model_performance_claim_authorized": False,
        "optimizer": "SciPy L-BFGS-B with analytic gradient; per-match Poisson negative log likelihood plus L2 penalty",
        "regularization": args.regularization,
        "max_iterations": args.max_iterations,
        "tolerance": args.tolerance,
        "fit_created_at_utc": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        **fitted,
    }
    artifact_bytes = json.dumps(
        artifact, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    ).encode("utf-8")
    artifact["fit_artifact_sha256"] = hashlib.sha256(artifact_bytes).hexdigest()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(artifact, indent=2, sort_keys=True, ensure_ascii=False, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    print(json.dumps({
        "output": str(args.output),
        "canonical_snapshot_rows": len(records),
        "training_rows": fitted["training_rows"],
        "competitions_fitted": fitted["competitions_fitted"],
        "competitions_skipped": len(fitted["competitions_skipped"]),
        "fit_artifact_sha256": artifact["fit_artifact_sha256"],
        "benchmark_eligible": False,
        "forecasting_authorized": False,
        "production_authorized": False,
    }, indent=2))


if __name__ == "__main__":
    main()

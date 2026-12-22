#!/usr/bin/env python3
"""Benchmark rolling feature construction against the reference implementation.

The generated records are synthetic and exist only to compare implementation
cost and exact feature output. Results are not production performance claims.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
import json
from statistics import median
from time import perf_counter

from omegaplus_engine.data.feature_dataset import build_v2_feature_dataset
from omegaplus_engine.data.schema_v2 import CanonicalMatchV2, to_feature_match_record
from omegaplus_engine.features.pre_match import build_team_form_features

UTC = timezone.utc


def synthetic_records(count: int) -> list[CanonicalMatchV2]:
    start = datetime(2010, 1, 1, tzinfo=UTC)
    records = []
    for index in range(count):
        kickoff = start + timedelta(hours=6 * index)
        records.append(CanonicalMatchV2(
            match_id=f"synthetic-{index:06d}",
            competition_id="synthetic-league",
            competition_name="Synthetic League",
            country="Synthetic",
            season="2010",
            round=None,
            match_date=kickoff.date(),
            kickoff_utc=kickoff,
            date_precision="timestamp",
            home_team=f"Team {index % 24:02d}",
            away_team=f"Team {(index + 1) % 24:02d}",
            home_goals=index % 4,
            away_goals=(index + 1) % 3,
            source="synthetic-benchmark",
            retrieved_at_utc=kickoff + timedelta(days=1),
            upstream_source="synthetic benchmark generator",
            upstream_source_url="https://example.org/synthetic-benchmark",
            upstream_licence="CC0-1.0",
        ))
    return records


def reference_features(records: list[CanonicalMatchV2], window: int) -> list[dict]:
    legacy = [to_feature_match_record(record) for record in records]
    output = []
    for index, target in enumerate(records):
        history = [row for row in legacy[:index] if row.kickoff_utc < target.kickoff_utc]
        output.append(build_team_form_features(
            history,
            home_team=target.home_team,
            away_team=target.away_team,
            kickoff_utc=target.kickoff_utc,
            window=window,
        ))
    return output


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--records", type=int, default=1500)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--window", type=int, default=5)
    args = parser.parse_args()
    if args.records < 1 or args.repeats < 1 or args.window < 1:
        parser.error("records, repeats and window must all be positive")

    records = synthetic_records(args.records)
    optimized_times = []
    reference_times = []
    for _ in range(args.repeats):
        started = perf_counter()
        optimized = build_v2_feature_dataset(records, window=args.window)
        optimized_times.append(perf_counter() - started)

        started = perf_counter()
        expected = reference_features(records, args.window)
        reference_times.append(perf_counter() - started)
        actual = [example.features for example in optimized.examples]
        if actual != expected:
            raise RuntimeError("optimized feature output differs from reference implementation")

    optimized_median = median(optimized_times)
    reference_median = median(reference_times)
    print(json.dumps({
        "synthetic_only": True,
        "records": args.records,
        "repeats": args.repeats,
        "window": args.window,
        "examples": len(optimized.examples),
        "feature_output_exact_match": True,
        "optimized_seconds_median": round(optimized_median, 6),
        "reference_seconds_median": round(reference_median, 6),
        "speedup_median": round(reference_median / optimized_median, 2),
    }, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Opt-in synthetic benchmark for indexed fixture reconciliation.

This benchmark never reads production or historical datasets. It compares the
production reconciliation function with a deliberately simple brute-force
candidate-graph reference on deterministic synthetic fixtures.

Run from the repository root:
    python scripts/benchmark_reconciliation.py --size 400 --repeats 3

Timing is informational, not a CI assertion. The reference and production
paths include different amounts of bookkeeping; treat ratios as directional,
not as a formal isolated-kernel speedup.
"""
from __future__ import annotations

import argparse
import json
import statistics
import time
import tracemalloc
from datetime import datetime, timedelta, timezone
from typing import Iterable

from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.data.reconciliation import reconcile_provider_records


BASE = datetime(2024, 1, 1, tzinfo=timezone.utc)


def _records(prefix: str, provider: str, offsets: Iterable[int]) -> list[MatchRecord]:
    return [
        MatchRecord(
            f"{prefix}-{index}",
            BASE + timedelta(seconds=offset),
            "Synthetic League",
            "Synthetic Home",
            "Synthetic Away",
            1,
            0,
            provider,
            BASE + timedelta(seconds=offset, days=1),
            "2023-24",
        )
        for index, offset in enumerate(offsets)
    ]


def _scenario(name: str, size: int) -> tuple[list[MatchRecord], list[MatchRecord], timedelta]:
    if name == "sparse":
        left_offsets = [index * 600 for index in range(size)]
        right_offsets = [index * 600 + (1 if index % 2 else -1) for index in range(size)]
        tolerance = timedelta(seconds=2)
    elif name == "medium":
        left_offsets = [index * 20 for index in range(size)]
        right_offsets = [index * 20 + (index % 3 - 1) * 5 for index in range(size)]
        tolerance = timedelta(seconds=12)
    else:
        # Every record lies within every other record's tolerance window.
        left_offsets = list(range(size))
        right_offsets = list(range(size))
        tolerance = timedelta(seconds=max(1, size))
    return (
        _records("left", "provider-left", left_offsets),
        _records("right", "provider-right", right_offsets),
        tolerance,
    )


def _brute_force_reference(
    left: list[MatchRecord], right: list[MatchRecord], tolerance: timedelta
) -> tuple[int, tuple[tuple[str, str], ...], tuple[str, ...], tuple[str, ...]]:
    """Return candidate-edge count and exact matched/ambiguous IDs via full scan."""
    window = tolerance.total_seconds()
    left_edges: dict[int, list[int]] = {}
    right_edges: dict[int, list[int]] = {}
    for i, lrec in enumerate(left):
        for j, rrec in enumerate(right):
            if (
                lrec.season != rrec.season
                or lrec.competition.casefold() != rrec.competition.casefold()
                or lrec.home_team.casefold() != rrec.home_team.casefold()
                or lrec.away_team.casefold() != rrec.away_team.casefold()
            ):
                continue
            delta = abs((lrec.kickoff_utc - rrec.kickoff_utc).total_seconds())
            if delta <= window:
                left_edges.setdefault(i, []).append(j)
                right_edges.setdefault(j, []).append(i)

    ambiguous_left: set[int] = set()
    ambiguous_right: set[int] = set()
    matched_pairs: list[tuple[str, str]] = []
    for i, possible in left_edges.items():
        if len(possible) != 1:
            ambiguous_left.add(i)
            ambiguous_right.update(possible)
            continue
        j = possible[0]
        competing_left = right_edges[j]
        if len(competing_left) != 1:
            ambiguous_left.update(competing_left)
            ambiguous_right.add(j)
            continue
        matched_pairs.append((left[i].match_id, right[j].match_id))

    return (
        sum(map(len, left_edges.values())),
        tuple(sorted(matched_pairs)),
        tuple(sorted(left[i].match_id for i in ambiguous_left)),
        tuple(sorted(right[j].match_id for j in ambiguous_right)),
    )


def _measure(callable_, repeats: int) -> dict[str, float | int]:
    durations: list[float] = []
    peaks: list[int] = []
    for _ in range(repeats):
        tracemalloc.start()
        start = time.perf_counter()
        callable_()
        durations.append(time.perf_counter() - start)
        _, peak = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        peaks.append(peak)
    return {
        "median_seconds": round(statistics.median(durations), 6),
        "min_seconds": round(min(durations), 6),
        "peak_tracemalloc_bytes_median": int(statistics.median(peaks)),
    }


def run(size: int, repeats: int) -> dict[str, object]:
    results: dict[str, object] = {
        "benchmark": "synthetic_fixture_reconciliation_v1",
        "synthetic_only": True,
        "size_per_provider": size,
        "repeats": repeats,
        "scenarios": [],
    }
    scenarios = results["scenarios"]
    assert isinstance(scenarios, list)
    for name in ("sparse", "medium", "dense"):
        left, right, tolerance = _scenario(name, size)
        production_result = reconcile_provider_records(
            left, right, kickoff_tolerance=tolerance
        )
        reference_counts = _brute_force_reference(left, right, tolerance)
        production_outcomes = (
            tuple(sorted((pair.left.match_id, pair.right.match_id)
                         for pair in production_result.matched)),
            production_result.ambiguous_left_ids,
            production_result.ambiguous_right_ids,
        )
        # Compare exact identities, not only aggregate counts: equal totals can
        # conceal a wrong pairing or the wrong ambiguity quarantine set.
        if production_outcomes != reference_counts[1:]:
            raise RuntimeError(
                f"{name} scenario disagrees with reference: "
                f"production={production_outcomes}, reference={reference_counts[1:]}"
            )
        scenarios.append({
            "name": name,
            "candidate_edges_reference": reference_counts[0],
            "matched_pairs": len(production_outcomes[0]),
            "ambiguous_left": len(production_outcomes[1]),
            "ambiguous_right": len(production_outcomes[2]),
            "indexed_production": _measure(
                lambda: reconcile_provider_records(
                    left, right, kickoff_tolerance=tolerance
                ),
                repeats,
            ),
            "brute_force_reference": _measure(
                lambda: _brute_force_reference(left, right, tolerance),
                repeats,
            ),
        })
    return results


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--size", type=int, default=400)
    parser.add_argument("--repeats", type=int, default=3)
    args = parser.parse_args()
    if args.size < 2 or args.size > 5000:
        parser.error("--size must be between 2 and 5000")
    if args.repeats < 1 or args.repeats > 20:
        parser.error("--repeats must be between 1 and 20")
    print(json.dumps(run(args.size, args.repeats), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()

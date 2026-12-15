"""Cross-check the global competition inventory against source coverage records.

Both registries are declarations, not proof of data quality or usage rights.
A link must be represented on both sides so stale one-sided mappings fail closed.
"""
from __future__ import annotations

from collections.abc import Mapping

from omegaplus_engine.data.competition_inventory import Competition
from omegaplus_engine.data.source_coverage import SourceCoverage


def validate_source_competition_links(
    inventory: Mapping[str, Competition],
    source_coverage: Mapping[str, SourceCoverage],
) -> dict[str, int]:
    """Require exact bidirectional agreement between declared source links.

    This validates registry consistency only. It does not verify evidence URLs,
    source contents, licence terms, season completeness, or training eligibility.
    """
    if not isinstance(inventory, Mapping) or not isinstance(source_coverage, Mapping):
        raise TypeError("inventory and source_coverage must be mappings")

    expected_by_source: dict[str, set[str]] = {
        source_id: set() for source_id in source_coverage
    }
    for competition_id, competition in inventory.items():
        if competition_id != competition.competition_id:
            raise ValueError(
                f"inventory key {competition_id!r} does not match "
                f"competition_id {competition.competition_id!r}"
            )
        for source_id in competition.source_ids:
            if source_id not in source_coverage:
                raise ValueError(
                    f"competition {competition_id!r} references unknown source "
                    f"{source_id!r}"
                )
            expected_by_source[source_id].add(competition_id)

    declared_links = 0
    for source_id, record in source_coverage.items():
        if source_id != record.source_id:
            raise ValueError(
                f"source coverage key {source_id!r} does not match "
                f"source_id {record.source_id!r}"
            )
        actual = set(record.competition_ids)
        expected = expected_by_source[source_id]
        missing = expected - actual
        extra = actual - expected
        if missing or extra:
            raise ValueError(
                f"source {source_id!r} link mismatch: "
                f"missing_from_source_coverage={sorted(missing)}, "
                f"missing_from_inventory={sorted(extra)}"
            )
        declared_links += len(actual)

    return {
        "competition_count": len(inventory),
        "source_count": len(source_coverage),
        "declared_source_competition_links": declared_links,
    }

"""Read-only structural audit for prospective observation predecessor links.

This reports storage/linkage defects only. It does not decide whether a correction
is factually valid, whether a result was publicly available, or whether evidence
is eligible for MODEL-11.
"""
from __future__ import annotations

from typing import Any

from .prospective_observation_capture import ProspectiveObservationStore


def audit_observation_chains(store: ProspectiveObservationStore) -> list[dict[str, Any]]:
    """Return deterministic structural findings without mutating capture records.

    A predecessor link is checked for existence, provider/event identity and
    timestamp ordering. Cycles are reported independently. No finding changes
    classification or strict-evidence eligibility.
    """
    if not isinstance(store, ProspectiveObservationStore):
        raise TypeError("store must be a ProspectiveObservationStore")

    rows = store.observations()
    by_id = {row["observation_id"]: row for row in rows}
    findings: list[dict[str, Any]] = []

    for row in rows:
        predecessor_id = row["previous_observation_id"]
        if not predecessor_id:
            continue
        predecessor = by_id.get(predecessor_id)
        if predecessor is None:
            findings.append({
                "code": "missing_predecessor",
                "observation_id": row["observation_id"],
                "predecessor_observation_id": predecessor_id,
            })
            continue
        if (predecessor["provider"], predecessor["provider_event_id"]) != (
            row["provider"], row["provider_event_id"]
        ):
            findings.append({
                "code": "predecessor_identity_mismatch",
                "observation_id": row["observation_id"],
                "predecessor_observation_id": predecessor_id,
            })
        if predecessor["collector_persisted_at_utc"] >= row["collector_persisted_at_utc"]:
            findings.append({
                "code": "predecessor_not_earlier",
                "observation_id": row["observation_id"],
                "predecessor_observation_id": predecessor_id,
            })

    # Follow each single-parent chain. Track path positions to detect cycles.
    reported_cycles: set[tuple[str, ...]] = set()
    for start_id in by_id:
        path: list[str] = []
        positions: dict[str, int] = {}
        current_id: str | None = start_id
        while current_id in by_id:
            if current_id in positions:
                cycle = tuple(sorted(path[positions[current_id]:]))
                if cycle not in reported_cycles:
                    reported_cycles.add(cycle)
                    findings.append({
                        "code": "predecessor_cycle",
                        "observation_ids": list(cycle),
                    })
                break
            positions[current_id] = len(path)
            path.append(current_id)
            current_id = by_id[current_id]["previous_observation_id"]

    return sorted(
        findings,
        key=lambda item: (
            item["code"],
            item.get("observation_id", ""),
            tuple(item.get("observation_ids", [])),
        ),
    )

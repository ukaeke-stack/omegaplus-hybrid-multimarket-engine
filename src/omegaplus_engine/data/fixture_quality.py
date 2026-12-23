"""Read-only quality audit for append-only fixture observations.

The audit reports suspicious data; it never edits or deletes source observations.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime
from typing import Iterable, Mapping, Any


_REQUIRED = (
    "fixture_id", "kickoff_utc", "competition", "home_team", "away_team",
    "status", "source", "retrieved_at_utc", "fingerprint",
)


def _parse_timestamp(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        return None
    return parsed


def audit_fixture_observations(
    observations: Iterable[Mapping[str, Any]],
    *,
    kickoff_tolerance_minutes: int = 5,
) -> dict[str, Any]:
    """Return deterministic quality findings for fixture-store row mappings.

    A provider may legitimately correct kickoff times and statuses. Small kickoff
    changes are tolerated; larger changes are flagged for review, never rewritten.
    """
    if (
        isinstance(kickoff_tolerance_minutes, bool)
        or not isinstance(kickoff_tolerance_minutes, int)
        or kickoff_tolerance_minutes < 0
    ):
        raise ValueError("kickoff_tolerance_minutes must be a non-negative integer")

    rows = list(observations)
    findings: list[dict[str, Any]] = []
    by_fixture: dict[tuple[str | None, str], list[tuple[int, Mapping[str, Any]]]] = defaultdict(list)
    seen_fingerprints: set[str] = set()

    for index, row in enumerate(rows):
        if not isinstance(row, Mapping):
            findings.append({"code": "invalid_observation", "row": index})
            continue
        missing = [field for field in _REQUIRED if row.get(field) in (None, "")]
        if missing:
            findings.append({
                "code": "missing_required_fields", "row": index, "fields": missing,
            })
            continue
        fixture_id = str(row["fixture_id"])
        raw_sport_id = row.get("sport_id")
        sport_id = raw_sport_id.strip() if isinstance(raw_sport_id, str) and raw_sport_id.strip() else None
        fixture_key = (sport_id, fixture_id)
        by_fixture[fixture_key].append((index, row))
        fingerprint = str(row["fingerprint"])
        if fingerprint in seen_fingerprints:
            findings.append({
                "code": "duplicate_observation_fingerprint",
                "row": index,
                "fixture_id": fixture_id,
            })
        seen_fingerprints.add(fingerprint)

        kickoff = _parse_timestamp(row["kickoff_utc"])
        retrieved = _parse_timestamp(row["retrieved_at_utc"])
        if kickoff is None or retrieved is None:
            findings.append({
                "code": "invalid_or_timezone_naive_timestamp",
                "row": index,
                "fixture_id": fixture_id,
            })
        elif retrieved < kickoff and str(row["status"]).upper() in {
            "FT", "AET", "PEN", "1H", "2H", "HT", "ET", "P"
        }:
            findings.append({
                "code": "observation_precedes_started_fixture",
                "row": index,
                "fixture_id": fixture_id,
                "status": str(row["status"]),
            })

    tolerance_seconds = kickoff_tolerance_minutes * 60
    for (sport_id, fixture_id), fixture_rows in sorted(by_fixture.items(), key=lambda item: ((item[0][0] or ""), item[0][1])):
        times = [
            _parse_timestamp(row["kickoff_utc"])
            for _, row in fixture_rows
        ]
        valid_times = [value for value in times if value is not None]
        if len(valid_times) > 1:
            spread = (max(valid_times) - min(valid_times)).total_seconds()
            if spread > tolerance_seconds:
                findings.append({
                    "code": "kickoff_time_conflict",
                    "sport_id": sport_id,
                    "fixture_id": fixture_id,
                    "spread_seconds": int(spread),
                    "observation_count": len(fixture_rows),
                })

        # A provider fixture ID should not silently change the event's identity.
        # Name/competition corrections are possible, so report rather than mutate.
        identity_fields = ("competition", "home_team", "away_team")
        for field in identity_fields:
            normalized_values = {
                " ".join(str(row[field]).casefold().split())
                for _, row in fixture_rows
            }
            if len(normalized_values) > 1:
                findings.append({
                    "code": "fixture_identity_field_conflict",
                    "sport_id": sport_id,
                    "fixture_id": fixture_id,
                    "field": field,
                    "distinct_values": sorted(normalized_values),
                    "observation_count": len(fixture_rows),
                })

    findings.sort(key=lambda item: (
        str(item.get("fixture_id", "")),
        str(item.get("code", "")),
        int(item.get("row", -1)),
    ))
    return {
        "observations_audited": len(rows),
        "fixture_ids_observed": len(by_fixture),
        "finding_count": len(findings),
        "status": "clean" if not findings else "review_required",
        "findings": findings,
        "mutations_performed": 0,
    }

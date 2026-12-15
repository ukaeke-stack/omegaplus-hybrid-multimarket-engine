"""Reproducible eligibility manifest for point-in-time historical feature history.

This module classifies local canonical records only. It does not construct
training examples, approve data rights, or enable model training.
"""
from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
import hashlib
import json

from omegaplus_engine.data.schema_v2 import CanonicalMatchV2


def _utc(value: datetime, field: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    return value.astimezone(timezone.utc)


def _team_map(values: Mapping[str, str]) -> dict[str, str]:
    if not isinstance(values, Mapping) or not values:
        raise ValueError("team_id_by_name must be a non-empty mapping")
    result: dict[str, str] = {}
    for name, team_id in values.items():
        if not isinstance(name, str) or not name.strip():
            raise ValueError("team names must be non-empty strings")
        if not isinstance(team_id, str) or not team_id.strip():
            raise ValueError("team IDs must be non-empty strings")
        key = " ".join(name.split()).casefold()
        if key in result and result[key] != team_id:
            raise ValueError(f"conflicting team identity aliases: {name!r}")
        result[key] = team_id
    return result


def _record_payload(record: CanonicalMatchV2) -> dict[str, object]:
    kickoff = (
        _utc(record.kickoff_utc, f"kickoff_utc[{record.match_id}]").isoformat()
        if record.kickoff_utc is not None else None
    )
    retrieved = _utc(record.retrieved_at_utc, f"retrieved_at_utc[{record.match_id}]").isoformat()
    return {
        "match_id": record.match_id,
        "competition_id": record.competition_id,
        "season": record.season,
        "match_date": record.match_date.isoformat(),
        "kickoff_utc": kickoff,
        "date_precision": record.date_precision,
        "home_team": record.home_team,
        "away_team": record.away_team,
        "home_goals": record.home_goals,
        "away_goals": record.away_goals,
        "upstream_source": record.upstream_source,
        "upstream_source_url": record.upstream_source_url,
        "upstream_licence": record.upstream_licence,
        "retrieved_at_utc": retrieved,
    }


def build_historical_eligibility_manifest(
    records: Sequence[CanonicalMatchV2],
    *,
    dataset_cutoff: datetime,
    available_at_by_match_id: Mapping[str, datetime],
    availability_evidence_by_match_id: Mapping[str, str],
    commercially_approved_match_ids: set[str] | frozenset[str],
    team_id_by_name: Mapping[str, str],
) -> dict[str, object]:
    """Create a stable manifest of rows eligible for pre-cutoff feature history.

    Eligibility requires explicit caller-supplied commercial approval, a
    timestamp-precision kickoff, independent availability evidence, an
    availability time no earlier than kickoff and strictly before cutoff,
    and resolved stable identities for both teams. Retrieval time is never
    used as a substitute for availability time.
    """
    cutoff = _utc(dataset_cutoff, "dataset_cutoff")
    if not isinstance(records, Sequence) or isinstance(records, (str, bytes)):
        raise ValueError("records must be a sequence of CanonicalMatchV2 rows")
    if not isinstance(available_at_by_match_id, Mapping):
        raise ValueError("available_at_by_match_id must be a mapping")
    if not isinstance(availability_evidence_by_match_id, Mapping):
        raise ValueError("availability_evidence_by_match_id must be a mapping")
    if not isinstance(commercially_approved_match_ids, (set, frozenset)):
        raise ValueError("commercially_approved_match_ids must be an explicit set")
    if any(not isinstance(value, str) or not value.strip() for value in commercially_approved_match_ids):
        raise ValueError("commercial approval IDs must be non-empty strings")

    identities = _team_map(team_id_by_name)
    rows = list(records)
    if any(not isinstance(row, CanonicalMatchV2) for row in rows):
        raise ValueError("records must contain only CanonicalMatchV2 rows")
    ids = [row.match_id for row in rows]
    if not rows:
        raise ValueError("records must not be empty")
    if len(ids) != len(set(ids)):
        raise ValueError("records contain duplicate match_id values")

    entries = []
    canonical_rows = []
    for row in sorted(rows, key=lambda item: item.match_id):
        payload = _record_payload(row)
        canonical_rows.append(payload)
        reasons: list[str] = []

        if row.match_id not in commercially_approved_match_ids:
            reasons.append("commercial_rights_not_approved")
        if row.date_precision != "timestamp" or row.kickoff_utc is None:
            reasons.append("timestamp_precision_required")
            kickoff = None
        else:
            kickoff = _utc(row.kickoff_utc, f"kickoff_utc[{row.match_id}]")
            if kickoff >= cutoff:
                reasons.append("kickoff_not_before_dataset_cutoff")

        available_value = available_at_by_match_id.get(row.match_id)
        evidence = availability_evidence_by_match_id.get(row.match_id)
        available = (
            _utc(available_value, f"available_at[{row.match_id}]")
            if available_value is not None else None
        )
        if available is None or not isinstance(evidence, str) or not evidence.strip():
            reasons.append("availability_evidence_missing")
        if available is not None:
            if kickoff is not None and available < kickoff:
                reasons.append("availability_precedes_kickoff")
            if available >= cutoff:
                reasons.append("not_available_by_dataset_cutoff")

        home_id = identities.get(" ".join(row.home_team.split()).casefold())
        away_id = identities.get(" ".join(row.away_team.split()).casefold())
        if home_id is None or away_id is None:
            reasons.append("team_identity_unresolved")
        elif home_id == away_id:
            reasons.append("home_away_identity_collision")

        entries.append({
            "match_id": row.match_id,
            "competition_id": row.competition_id,
            "season": row.season,
            "home_team_id": home_id,
            "away_team_id": away_id,
            "available_at_utc": available.isoformat().replace("+00:00", "Z") if available else None,
            "availability_evidence_ref": evidence if isinstance(evidence, str) and evidence.strip() else None,
            "eligible_for_point_in_time_feature_history": not reasons,
            "exclusion_reasons": sorted(set(reasons)),
        })

    fingerprint_input = {
        "manifest_schema": "omegaplus-historical-eligibility-v1",
        "dataset_cutoff_utc": cutoff.isoformat().replace("+00:00", "Z"),
        "canonical_records": canonical_rows,
        "commercially_approved_match_ids": sorted(commercially_approved_match_ids),
        "availability": {
            row.match_id: {
                "available_at_utc": (
                    _utc(available_at_by_match_id[row.match_id], f"available_at[{row.match_id}]")
                    .isoformat().replace("+00:00", "Z")
                    if available_at_by_match_id.get(row.match_id) is not None else None
                ),
                "evidence_ref": (
                    availability_evidence_by_match_id.get(row.match_id)
                    if isinstance(availability_evidence_by_match_id.get(row.match_id), str) else None
                ),
            }
            for row in sorted(rows, key=lambda item: item.match_id)
        },
        "team_id_by_name": dict(sorted(identities.items())),
    }
    encoded = json.dumps(fingerprint_input, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    counts = Counter(
        reason for entry in entries for reason in entry["exclusion_reasons"]
    )
    eligible_count = sum(bool(entry["eligible_for_point_in_time_feature_history"]) for entry in entries)
    return {
        "manifest_schema": "omegaplus-historical-eligibility-v1",
        "dataset_fingerprint": hashlib.sha256(encoded).hexdigest(),
        "dataset_cutoff_utc": cutoff.isoformat().replace("+00:00", "Z"),
        "record_count": len(entries),
        "eligible_for_point_in_time_feature_history": eligible_count,
        "excluded_record_count": len(entries) - eligible_count,
        "exclusion_reason_counts": dict(sorted(counts.items())),
        "entries": entries,
        "training_eligible": False,
        "training_eligibility_reason": (
            "This manifest only establishes point-in-time feature-history eligibility. "
            "It does not build labels or training examples, prove source rights, assess "
            "representativeness, or authorize model training."
        ),
    }

"""Source-to-competition coverage declarations with explicit evidence states.

A source being listed here is not proof that it contains a competition or that
its terms permit commercial model training. Empty mappings remain unknown.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import json

COVERAGE_STATES = {"not_assessed", "candidate_unverified", "verified"}
RIGHTS_STATES = {
    "commercial_use_reviewed",
    "research_only_permission_required",
    "permission_pending",
    "unknown",
}


@dataclass(frozen=True, slots=True)
class SourceCoverage:
    source_id: str
    coverage_state: str
    rights_state: str
    competition_ids: tuple[str, ...] = ()
    seasons_observed: tuple[str, ...] = ()
    evidence_refs: tuple[str, ...] = ()
    notes: str = ""

    def __post_init__(self):
        if not self.source_id.strip():
            raise ValueError("source_id cannot be empty")
        if self.coverage_state not in COVERAGE_STATES:
            raise ValueError(f"unsupported coverage_state: {self.coverage_state}")
        if self.rights_state not in RIGHTS_STATES:
            raise ValueError(f"unsupported rights_state: {self.rights_state}")
        for field in ("competition_ids", "seasons_observed", "evidence_refs"):
            values = getattr(self, field)
            if len(set(values)) != len(values):
                raise ValueError(f"{field} must not contain duplicates")
            if not all(isinstance(value, str) and value.strip() for value in values):
                raise ValueError(f"{field} must contain only non-empty strings")
        if self.coverage_state == "not_assessed" and (self.competition_ids or self.seasons_observed):
            raise ValueError("not_assessed sources cannot claim competition or season coverage")
        if self.coverage_state == "verified" and not self.evidence_refs:
            raise ValueError("verified coverage requires at least one evidence reference")


def load_source_coverage(
    path: str | Path,
    *,
    known_source_ids: set[str],
    known_competition_ids: set[str],
) -> dict[str, SourceCoverage]:
    """Load mappings and fail closed on unknown source or competition IDs."""
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(payload, list):
        raise ValueError("source coverage registry must be a JSON array")
    result = {}
    for index, raw in enumerate(payload, 1):
        if not isinstance(raw, dict):
            raise ValueError(f"source coverage entry {index} must be an object")
        item = dict(raw)
        for field in ("competition_ids", "seasons_observed", "evidence_refs"):
            if field in item:
                if not isinstance(item[field], list):
                    raise ValueError(f"{field} must be an array")
                item[field] = tuple(item[field])
        record = SourceCoverage(**item)
        if record.source_id not in known_source_ids:
            raise ValueError(f"unknown source_id: {record.source_id}")
        unknown = set(record.competition_ids) - known_competition_ids
        if unknown:
            raise ValueError(f"unknown competition_ids: {sorted(unknown)}")
        if record.source_id in result:
            raise ValueError(f"duplicate source_id: {record.source_id}")
        result[record.source_id] = record
    return dict(sorted(result.items()))


def summarize_source_coverage(
    records: dict[str, SourceCoverage],
) -> dict[str, object]:
    """Summarize verified/candidate mappings without upgrading unknown evidence."""
    by_state = {state: 0 for state in sorted(COVERAGE_STATES)}
    by_rights = {state: 0 for state in sorted(RIGHTS_STATES)}
    competition_sources: dict[str, list[str]] = {}
    for source_id, record in records.items():
        by_state[record.coverage_state] += 1
        by_rights[record.rights_state] += 1
        for competition_id in record.competition_ids:
            competition_sources.setdefault(competition_id, []).append(source_id)
    return {
        "source_count": len(records),
        "coverage_states": by_state,
        "rights_states": by_rights,
        "competition_sources": {
            key: sorted(value) for key, value in sorted(competition_sources.items())
        },
    }

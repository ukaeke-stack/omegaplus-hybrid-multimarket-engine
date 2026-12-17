"""Conservative dependency-component construction for holdout fixtures.

Fixtures sharing any declared dependency key are joined into one connected
component. Components are suitable as conservative resampling blocks only if
the supplied dependency keys cover the material dependence structure.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
import hashlib
import json


_SCHEMA = "omegaplus-dependency-components-v1"
_FIELDS = {"fixture_id", "home_team_id", "away_team_id", "competition_season_id", "time_block_id"}


def _canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def build_dependency_components(fixtures: Sequence[Mapping]) -> dict:
    """Return deterministic connected components from shared teams, seasons, and time blocks."""
    if not isinstance(fixtures, Sequence) or isinstance(fixtures, (str, bytes)) or not fixtures:
        raise ValueError("fixtures must be a non-empty sequence")
    normalized = {}
    for index, row in enumerate(fixtures):
        if not isinstance(row, Mapping) or set(row) != _FIELDS:
            raise ValueError(f"fixture {index} does not match the exact dependency schema")
        fixture_id = row["fixture_id"]
        if not isinstance(fixture_id, str) or not fixture_id.strip():
            raise ValueError(f"fixture {index} fixture_id must be non-empty")
        fixture_id = fixture_id.strip()
        if fixture_id in normalized:
            raise ValueError(f"duplicate fixture_id: {fixture_id}")
        clean = {"fixture_id": fixture_id}
        for field in ("home_team_id", "away_team_id", "competition_season_id", "time_block_id"):
            value = row[field]
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{field} must be a non-empty string for {fixture_id}")
            clean[field] = value.strip()
        if clean["home_team_id"] == clean["away_team_id"]:
            raise ValueError(f"home and away teams must differ for {fixture_id}")
        normalized[fixture_id] = clean

    parent = {fixture_id: fixture_id for fixture_id in normalized}

    def find(item):
        while parent[item] != item:
            parent[item] = parent[parent[item]]
            item = parent[item]
        return item

    def union(left, right):
        a, b = find(left), find(right)
        if a != b:
            # Lexical root selection makes the result independent of input order.
            low, high = sorted((a, b))
            parent[high] = low

    key_owner = {}
    for fixture_id in sorted(normalized):
        row = normalized[fixture_id]
        keys = (
            ("team", row["home_team_id"]),
            ("team", row["away_team_id"]),
            ("competition_season", row["competition_season_id"]),
            ("time_block", row["time_block_id"]),
        )
        for key in keys:
            if key in key_owner:
                union(fixture_id, key_owner[key])
            else:
                key_owner[key] = fixture_id

    members = {}
    for fixture_id in sorted(normalized):
        members.setdefault(find(fixture_id), []).append(fixture_id)
    components = [
        {"component_id": min(group), "fixture_ids": group, "fixture_count": len(group)}
        for group in sorted(members.values(), key=lambda group: min(group))
    ]
    fixture_to_component = {
        fixture_id: component["component_id"]
        for component in components
        for fixture_id in component["fixture_ids"]
    }
    payload = {
        "schema": _SCHEMA,
        "dependency_fields": ["home_team_id", "away_team_id", "competition_season_id", "time_block_id"],
        "fixture_count": len(normalized),
        "component_count": len(components),
        "components": components,
        "fixture_to_component": fixture_to_component,
        "conservative_transitive_closure": True,
        "limitations": [
            "Dependency keys are caller-supplied and do not prove that all material dependence has been captured.",
            "Transitive linking can create very large components or a single component; this is a valid warning, not a reason to split components after inspecting outcomes.",
            "The method assumes fixtures sharing any declared team, competition-season, or time block may be dependent.",
            "Undeclared shared shocks, teams under different identifiers, and dependence across supplied time-block boundaries remain possible."
        ],
    }
    fingerprint = hashlib.sha256(_canonical(payload).encode()).hexdigest()
    return {**payload, "manifest_fingerprint": fingerprint}

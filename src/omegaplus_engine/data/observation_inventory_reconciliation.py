"""Reconcile observed source competition labels to reviewed inventory mappings.

This is an evidence report only: it never changes registry states, rights,
season completeness, inventory stages, or training eligibility.
"""
from __future__ import annotations

from pathlib import Path
import json
from collections.abc import Mapping

from omegaplus_engine.data.competition_inventory import Competition
from omegaplus_engine.data.source_coverage import SourceCoverage


def load_observation_mappings(path: str | Path, *, known_source_ids: set[str], known_competition_ids: set[str]) -> dict[tuple[str, str], dict[str, str]]:
    """Load explicit, reviewed source-label-to-inventory mappings."""
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(payload, list):
        raise ValueError("observation mapping registry must be a JSON array")
    result: dict[tuple[str, str], dict[str, str]] = {}
    for index, raw in enumerate(payload, 1):
        if not isinstance(raw, dict):
            raise ValueError(f"mapping entry {index} must be an object")
        values = {field: raw.get(field) for field in ("source_id", "observed_competition", "competition_id", "mapping_ref")}
        for field, value in values.items():
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"mapping entry {index} has invalid {field}")
        source_id = values["source_id"]
        label = values["observed_competition"]
        competition_id = values["competition_id"]
        if source_id not in known_source_ids:
            raise ValueError(f"mapping entry {index} has unknown source_id: {source_id}")
        if competition_id not in known_competition_ids:
            raise ValueError(f"mapping entry {index} has unknown competition_id: {competition_id}")
        key = (source_id, label)
        if key in result:
            raise ValueError(f"duplicate observation mapping: {source_id} :: {label}")
        result[key] = {"competition_id": competition_id, "mapping_ref": values["mapping_ref"]}
    return dict(sorted(result.items()))


def assess_observation_coverage(observation_report: Mapping[str, object], inventory: Mapping[str, Competition], source_coverage: Mapping[str, SourceCoverage], mappings: Mapping[tuple[str, str], Mapping[str, str]]) -> dict[str, object]:
    """Report mapped observations and inventory gaps without upgrading states."""
    raw_counts = observation_report.get("source_competition_match_counts")
    if not isinstance(raw_counts, list):
        raise ValueError("observation report lacks source_competition_match_counts")
    observed: dict[tuple[str, str], int] = {}
    for index, item in enumerate(raw_counts, 1):
        if not isinstance(item, dict):
            raise ValueError(f"source competition observation {index} must be an object")
        source_id, label, count = item.get("source_id"), item.get("competition_label"), item.get("observed_match_rows")
        if not isinstance(source_id, str) or not source_id.strip():
            raise ValueError(f"source competition observation {index} has invalid source_id")
        if not isinstance(label, str) or not label.strip():
            raise ValueError(f"source competition observation {index} has invalid competition_label")
        if not isinstance(count, int) or isinstance(count, bool) or count < 0:
            raise ValueError(f"source competition observation {index} has invalid observed_match_rows")
        if source_id not in source_coverage:
            raise ValueError(f"observation references source without coverage record: {source_id}")
        key = (source_id, label)
        if key in observed:
            raise ValueError(f"duplicate source competition observation: {source_id} :: {label}")
        observed[key] = count
    for key, mapping in mappings.items():
        if key[0] not in source_coverage:
            raise ValueError(f"mapping references source without coverage record: {key[0]}")
        if not key[1].strip():
            raise ValueError("mapping observed competition label cannot be empty")
        if mapping.get("competition_id") not in inventory:
            raise ValueError(f"mapping references unknown competition: {mapping.get('competition_id')}")
        if not isinstance(mapping.get("mapping_ref"), str) or not mapping["mapping_ref"].strip():
            raise ValueError("mapping_ref must be a non-empty review reference")
    unmapped = [{"source_id": source_id, "competition_label": label, "observed_match_rows": count} for (source_id, label), count in sorted(observed.items()) if (source_id, label) not in mappings]
    mapped = []
    observed_by_competition: dict[str, list[dict[str, object]]] = {}
    for (source_id, label), count in sorted(observed.items()):
        mapping = mappings.get((source_id, label))
        if mapping is None:
            continue
        source = source_coverage[source_id]
        competition_id = mapping["competition_id"]
        item = {"source_id": source_id, "competition_label": label, "competition_id": competition_id, "observed_match_rows": count, "mapping_ref": mapping["mapping_ref"], "source_coverage_state": source.coverage_state, "rights_state": source.rights_state, "season_completeness": "not_assessed", "training_eligibility": "not_approved"}
        mapped.append(item)
        observed_by_competition.setdefault(competition_id, []).append(item)
    inventory_gaps = []
    for competition_id, competition in sorted(inventory.items()):
        rows = observed_by_competition.get(competition_id, [])
        inventory_gaps.append({"competition_id": competition_id, "competition_name": competition.name, "priority": competition.priority, "coverage_stage": competition.coverage_stage, "observation_status": "observed_source_rows_only" if rows else "no_mapped_source_observations", "mapped_source_count": len({row["source_id"] for row in rows}), "observed_match_rows": sum(row["observed_match_rows"] for row in rows), "season_completeness": "not_assessed", "rights_review": "independent_per_source"})
    priority_gap_summary = []
    for priority in sorted({item["priority"] for item in inventory_gaps}):
        tier_rows = [item for item in inventory_gaps if item["priority"] == priority]
        priority_gap_summary.append({
            "priority": priority,
            "inventory_competition_count": len(tier_rows),
            "with_observed_source_rows": sum(item["observation_status"] == "observed_source_rows_only" for item in tier_rows),
            "without_mapped_source_observations": sum(item["observation_status"] == "no_mapped_source_observations" for item in tier_rows),
        })
    highest_priority_unobserved = [
        {"competition_id": item["competition_id"], "competition_name": item["competition_name"], "priority": item["priority"]}
        for item in sorted(inventory_gaps, key=lambda item: (item["priority"], item["competition_name"].casefold()))
        if item["observation_status"] == "no_mapped_source_observations"
    ][:10]
    priority_gap_summary = []
    for priority in sorted({item["priority"] for item in inventory_gaps}):
        tier_rows = [item for item in inventory_gaps if item["priority"] == priority]
        priority_gap_summary.append({
            "priority": priority,
            "inventory_competition_count": len(tier_rows),
            "with_observed_source_rows": sum(item["observation_status"] == "observed_source_rows_only" for item in tier_rows),
            "without_mapped_source_observations": sum(item["observation_status"] == "no_mapped_source_observations" for item in tier_rows),
        })
    highest_priority_unobserved = [
        {"competition_id": item["competition_id"], "competition_name": item["competition_name"], "priority": item["priority"]}
        for item in sorted(inventory_gaps, key=lambda item: (item["priority"], item["competition_name"].casefold()))
        if item["observation_status"] == "no_mapped_source_observations"
    ][:10]
    return {"report_version": "observation_inventory_reconciliation_v1", "assessment_scope": "explicit_source_label_mappings_and_observed_rows_only", "input_observation_fingerprint": observation_report.get("input_sha256"), "mapped_observation_count": len(mapped), "unmapped_observation_count": len(unmapped), "mapped_observations": mapped, "unmapped_observations": unmapped, "inventory_gaps": inventory_gaps, "priority_gap_summary": priority_gap_summary, "highest_priority_unobserved_competitions": highest_priority_unobserved, "state_changes": [], "training_eligibility": "not_approved", "limitations": ["observed rows do not prove complete competition or season coverage", "competition identity is assigned only through explicit reviewed mappings", "source coverage state and rights state are reported independently and never upgraded", "inventory coverage stages and season declarations are not modified"]}

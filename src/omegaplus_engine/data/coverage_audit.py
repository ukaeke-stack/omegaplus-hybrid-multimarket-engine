"""End-to-end audit for declared competition/source coverage registries."""
from __future__ import annotations
import json
from pathlib import Path
from omegaplus_engine.data.competition_inventory import load_competition_inventory, summarize_inventory
from omegaplus_engine.data.coverage_registry import validate_source_competition_links
from omegaplus_engine.data.source_coverage import load_source_coverage, summarize_source_coverage

def load_registered_source_ids(path: str | Path) -> set[str]:
    """Read stable source IDs from the source registry without enabling them."""
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(payload, list):
        raise ValueError("source registry must be a JSON array")
    result: set[str] = set()
    for index, item in enumerate(payload, 1):
        if not isinstance(item, dict):
            raise ValueError(f"source entry {index} must be an object")
        source_id = item.get("source_id")
        if not isinstance(source_id, str) or not source_id.strip():
            raise ValueError(f"source entry {index} has an invalid source_id")
        if source_id in result:
            raise ValueError(f"duplicate source_id: {source_id}")
        result.add(source_id)
    return result

def audit_coverage_registries(inventory_path: str | Path, coverage_path: str | Path, sources_path: str | Path) -> dict[str, object]:
    """Load all declarations and return a consistency-only report."""
    inventory = load_competition_inventory(inventory_path)
    source_ids = load_registered_source_ids(sources_path)
    coverage = load_source_coverage(coverage_path, known_source_ids=source_ids, known_competition_ids=set(inventory))
    links = validate_source_competition_links(inventory, coverage)
    return {
        "audit_status": "consistent",
        "validation_scope": "registry_declarations_only",
        "inventory": summarize_inventory(inventory),
        "source_coverage": summarize_source_coverage(coverage),
        "links": links,
    }

""""Global-first competition inventory and evidence-based coverage tracking."""
from __future__ import annotations
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
import json

PRIORITY_TIERS = ("P0", "P1", "P2", "P3", "P4", "P5", "P6")
COVERAGE_STAGES = ("not_assessed", "source_identified", "acquisition_ready", "acquired", "parsed", "quality_approved", "training_eligible", "blocked")
COMPETITION_TYPES = {"national_team", "continental_club", "domestic_league", "domestic_cup"}

@dataclass(frozen=True, slots=True)
class Competition:
    competition_id: str
    name: str
    priority: str
    competition_type: str
    region: str
    country: str | None = None
    coverage_stage: str = "not_assessed"
    source_ids: tuple[str, ...] = ()
    seasons_observed: tuple[str, ...] = ()
    notes: str = ""

    def __post_init__(self):
        for field in ("competition_id", "name", "region"):
            value = getattr(self, field)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{field} must be a non-empty string")
        if self.priority not in PRIORITY_TIERS:
            raise ValueError(f"unsupported priority: {self.priority}")
        if self.competition_type not in COMPETITION_TYPES:
            raise ValueError(f"unsupported competition_type: {self.competition_type}")
        if self.coverage_stage not in COVERAGE_STAGES:
            raise ValueError(f"unsupported coverage_stage: {self.coverage_stage}")
        if self.country is not None and not self.country.strip():
            raise ValueError("country must be null or a non-empty string")
        if len(set(self.source_ids)) != len(self.source_ids):
            raise ValueError("source_ids must not contain duplicates")
        if len(set(self.seasons_observed)) != len(self.seasons_observed):
            raise ValueError("seasons_observed must not contain duplicates")

def load_competition_inventory(path: str | Path) -> dict[str, Competition]:
    """Load inventory entries and reject malformed or duplicate stable IDs."""
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(payload, list):
        raise ValueError("competition inventory must be a JSON array")
    inventory = {}
    for index, raw in enumerate(payload, 1):
        if not isinstance(raw, dict):
            raise ValueError(f"competition entry {index} must be an object")
        item = dict(raw)
        for key in ("source_ids", "seasons_observed"):
            if key in item:
                if not isinstance(item[key], list) or not all(isinstance(v, str) and v.strip() for v in item[key]):
                    raise ValueError(f"{key} must be an array of non-empty strings")
                item[key] = tuple(item[key])
        competition = Competition(**item)
        if competition.competition_id in inventory:
            raise ValueError(f"duplicate competition_id: {competition.competition_id}")
        inventory[competition.competition_id] = competition
    return dict(sorted(inventory.items(), key=lambda pair: (PRIORITY_TIERS.index(pair[1].priority), pair[1].name.casefold())))

def summarize_inventory(inventory: dict[str, Competition]) -> dict[str, object]:
    """Report declared inventory and observed workflow stages without inference."""
    tiers = Counter(item.priority for item in inventory.values())
    stages = Counter(item.coverage_stage for item in inventory.values())
    return {
        "competition_count": len(inventory),
        "priority_tiers": {tier: tiers.get(tier, 0) for tier in PRIORITY_TIERS},
        "coverage_stages": {stage: stages.get(stage, 0) for stage in COVERAGE_STAGES},
        "competitions": [{"competition_id": c.competition_id, "name": c.name, "priority": c.priority, "coverage_stage": c.coverage_stage, "source_ids": list(c.source_ids), "seasons_observed": list(c.seasons_observed)} for c in inventory.values()],
    }

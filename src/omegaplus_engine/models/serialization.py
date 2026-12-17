"""Versioned, JSON-only persistence for fitted expected-goals models.

Pickle is intentionally not used: model files are portable data, not executable objects.
"""
from __future__ import annotations

from datetime import datetime
import json
import math
from pathlib import Path
from typing import Any

from omegaplus_engine.models.expected_goals import ExpectedGoalsModel, RateStats

SCHEMA = "omegaplus-expected-goals-v2"


def _finite_positive(value: Any, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{field} must be a number")
    result = float(value)
    if not math.isfinite(result) or result <= 0:
        raise ValueError(f"{field} must be finite and positive")
    return result


def model_to_dict(model: ExpectedGoalsModel) -> dict[str, Any]:
    """Return a deterministic JSON-compatible representation."""
    def rates(items: dict[tuple[str, str], RateStats]) -> list[dict[str, Any]]:
        return [
            {"competition": comp, "team": team, "matches": stat.matches,
             "goals_for": stat.goals_for, "goals_against": stat.goals_against}
            for (comp, team), stat in sorted(items.items())
        ]

    return {
        "schema": SCHEMA,
        "fit_cutoff_utc": model.fit_cutoff_utc.isoformat(),
        "prior_strength": model.prior_strength,
        "global_home_goals": model.global_home_goals,
        "global_away_goals": model.global_away_goals,
        "competition_rates": [
            {"competition": comp, "home_goals": pair[0], "away_goals": pair[1]}
            for comp, pair in sorted(model.competition_rates.items())
        ],
        "team_home": rates(model.team_home),
        "team_away": rates(model.team_away),
        "training_rows": model.training_rows,
        "training_fingerprint": model.training_fingerprint,
    }


def model_from_dict(payload: Any) -> ExpectedGoalsModel:
    """Validate and reconstruct a model from untrusted JSON-compatible data."""
    required = {"schema", "fit_cutoff_utc", "prior_strength", "global_home_goals",
                "global_away_goals", "competition_rates", "team_home", "team_away",
                "training_rows", "training_fingerprint"}
    if not isinstance(payload, dict) or set(payload) != required:
        raise ValueError("model payload has missing or unexpected fields")
    if payload["schema"] != SCHEMA:
        raise ValueError("unsupported model schema")
    try:
        cutoff = datetime.fromisoformat(payload["fit_cutoff_utc"].replace("Z", "+00:00"))
    except (AttributeError, TypeError, ValueError) as exc:
        raise ValueError("invalid fit_cutoff_utc") from exc
    if cutoff.tzinfo is None or cutoff.utcoffset() is None:
        raise ValueError("fit_cutoff_utc must be timezone-aware")

    prior = _finite_positive(payload["prior_strength"], "prior_strength")
    global_home = _finite_positive(payload["global_home_goals"], "global_home_goals")
    global_away = _finite_positive(payload["global_away_goals"], "global_away_goals")
    rows = payload["training_rows"]
    if isinstance(rows, bool) or not isinstance(rows, int) or rows <= 0:
        raise ValueError("training_rows must be a positive integer")

    comp_rates: dict[str, tuple[float, float]] = {}
    if not isinstance(payload["competition_rates"], list):
        raise ValueError("competition_rates must be a list")
    for item in payload["competition_rates"]:
        if not isinstance(item, dict) or set(item) != {"competition", "home_goals", "away_goals"}:
            raise ValueError("invalid competition rate entry")
        comp = item["competition"]
        if not isinstance(comp, str) or not comp.strip() or comp in comp_rates:
            raise ValueError("invalid or duplicate competition key")
        comp_rates[comp] = (_finite_positive(item["home_goals"], "home_goals"),
                            _finite_positive(item["away_goals"], "away_goals"))

    def parse_team_rates(items: Any) -> dict[tuple[str, str], RateStats]:
        if not isinstance(items, list):
            raise ValueError("team rate collection must be a list")
        output: dict[tuple[str, str], RateStats] = {}
        for item in items:
            if not isinstance(item, dict) or set(item) != {
                "competition", "team", "matches", "goals_for", "goals_against"
            }:
                raise ValueError("invalid team rate entry")
            comp, team = item["competition"], item["team"]
            if not isinstance(comp, str) or not comp or not isinstance(team, str) or not team:
                raise ValueError("team rate keys must be non-empty strings")
            key = (comp, team)
            if key in output:
                raise ValueError("duplicate team rate key")
            values = (item["matches"], item["goals_for"], item["goals_against"])
            if any(isinstance(v, bool) or not isinstance(v, int) or v < 0 for v in values):
                raise ValueError("team statistics must be non-negative integers")
            if values[0] <= 0:
                raise ValueError("team matches must be positive")
            output[key] = RateStats(*values)
        return output

    fingerprint = payload["training_fingerprint"]
    if not isinstance(fingerprint, str) or len(fingerprint) != 64 or any(ch not in "0123456789abcdef" for ch in fingerprint):
        raise ValueError("training_fingerprint must be a lowercase SHA-256 hex digest")

    return ExpectedGoalsModel(
        fit_cutoff_utc=cutoff,
        prior_strength=prior,
        global_home_goals=global_home,
        global_away_goals=global_away,
        competition_rates=comp_rates,
        team_home=parse_team_rates(payload["team_home"]),
        team_away=parse_team_rates(payload["team_away"]),
        training_rows=rows,
        training_fingerprint=fingerprint,
    )


def save_model(model: ExpectedGoalsModel, path: str | Path) -> None:
    """Write a stable, human-readable JSON model file."""
    Path(path).write_text(
        json.dumps(model_to_dict(model), sort_keys=True, indent=2) + "\\n",
        encoding="utf-8",
    )


def load_model(path: str | Path) -> ExpectedGoalsModel:
    """Load and validate a JSON model file."""
    try:
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError("unable to read valid model JSON") from exc
    return model_from_dict(payload)

"""Non-chronological, research-only MODEL-11 fitting from licensed WFD snapshots.

This path deliberately ignores match dates and result-publication timestamps. It
can estimate static competition/team goal rates from an unordered historical
snapshot, but it cannot support rolling features, temporal validation,
backtesting, forecasting authorization, benchmark eligibility or production.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import math
import re
from typing import Iterable

from omegaplus_engine.data.adapters_wfd import WorldFootballDatabaseRecord
from omegaplus_engine.models.attack_defence_expected_goals import (
    _key,
    _objective_gradient,
)

_SHA256 = re.compile(r"[0-9a-f]{64}")


@dataclass(frozen=True, slots=True)
class UnorderedHistoricalModel11:
    """Experimental parameter fit with no chronology or downstream authority."""

    source_release_sha256: str
    dataset_fingerprint: str
    competition_id: str
    competition_name: str
    intercept: float
    home_advantage: float
    attack: dict[str, float]
    defence: dict[str, float]
    training_rows: int
    excluded_unapproved_rows: int
    approved_licences: tuple[str, ...]
    regularization: float
    iterations: int
    converged: bool
    chronology_used: bool = False
    benchmark_eligible: bool = False
    forecasting_authorized: bool = False
    production_authorized: bool = False

    def estimate_fixture_rates(self, *, home_team: str, away_team: str) -> dict[str, object]:
        """Return experimental expected-goals rates, not an authorized forecast."""
        home, away = _key(home_team), _key(away_team)
        if not home or not away or home == away:
            raise ValueError("home_team and away_team must be distinct non-empty names")
        eta_home = self.intercept + self.home_advantage + self.attack.get(home, 0.0) - self.defence.get(away, 0.0)
        eta_away = self.intercept + self.attack.get(away, 0.0) - self.defence.get(home, 0.0)
        if not -8.0 <= eta_home <= math.log(50.0) or not -8.0 <= eta_away <= math.log(50.0):
            raise ArithmeticError("estimated rate is outside the validated numerical range")
        return {
            "home_expected_goals": math.exp(eta_home),
            "away_expected_goals": math.exp(eta_away),
            "method": "model_11_unordered_historical_snapshot",
            "dataset_fingerprint": self.dataset_fingerprint,
            "benchmark_eligible": False,
            "forecasting_authorized": False,
            "production_authorized": False,
            "warning": "Experimental in-sample rate estimate; not a validated match forecast.",
        }


def _normalise_licence(value: str) -> str:
    return " ".join(value.strip().casefold().replace("_", " ").split())


def fit_model_11_unordered_historical_snapshot(
    records: Iterable[WorldFootballDatabaseRecord],
    *,
    source_release_sha256: str,
    competition_id: str,
    approved_training_licences: Iterable[str],
    regularization: float = 0.05,
    max_iterations: int = 5000,
    tolerance: float = 1e-7,
    minimum_rows: int = 20,
) -> UnorderedHistoricalModel11:
    """Fit one competition without using dates or publication-availability times.

    Exact row-level licence terms must be explicitly allowlisted by the caller.
    Rows outside that allowlist are counted and excluded. No date field is read:
    date-only and unknown-date rows are treated identically for this static fit.
    """
    if not isinstance(source_release_sha256, str) or _SHA256.fullmatch(source_release_sha256.lower()) is None:
        raise ValueError("source_release_sha256 must be a 64-character SHA-256 digest")
    if not isinstance(competition_id, str) or not competition_id.strip():
        raise ValueError("competition_id must be a non-empty string")
    if isinstance(regularization, bool) or not isinstance(regularization, (int, float)) or not math.isfinite(regularization) or regularization < 1e-8:
        raise ValueError("regularization must be finite and >= 1e-8")
    if isinstance(tolerance, bool) or not isinstance(tolerance, (int, float)) or not math.isfinite(tolerance) or tolerance < 1e-12:
        raise ValueError("tolerance must be finite and >= 1e-12")
    if isinstance(max_iterations, bool) or not isinstance(max_iterations, int) or max_iterations < 1:
        raise ValueError("max_iterations must be a positive integer")
    if isinstance(minimum_rows, bool) or not isinstance(minimum_rows, int) or minimum_rows < 20:
        raise ValueError("minimum_rows must be an integer >= 20")

    if isinstance(approved_training_licences, (str, bytes)):
        raise ValueError("approved_training_licences must be an iterable of exact licence strings")
    approved = tuple(sorted({
        _normalise_licence(item)
        for item in approved_training_licences
        if isinstance(item, str) and item.strip()
    }))
    if not approved:
        raise PermissionError("an explicit non-empty row-level training licence allowlist is required")

    supplied = list(records)
    if not supplied:
        raise ValueError("historical snapshot contains no records")
    if any(not isinstance(row, WorldFootballDatabaseRecord) for row in supplied):
        raise ValueError("records must contain WorldFootballDatabaseRecord values")
    ids = [row.match_id for row in supplied]
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate match_id values are not allowed")

    competition = competition_id.strip()
    candidates = [row for row in supplied if row.competition_id == competition]
    rows = sorted(
        (row for row in candidates if _normalise_licence(row.upstream_licence) in approved),
        key=lambda row: row.match_id,
    )
    excluded = len(candidates) - len(rows)
    if len(rows) < minimum_rows:
        raise ValueError(
            f"at least {minimum_rows} licensed rows are required for this competition; "
            f"found {len(rows)} approved and {excluded} excluded by licence"
        )
    teams = sorted({_key(row.home_team) for row in rows} | {_key(row.away_team) for row in rows})
    if len(teams) < 4:
        raise ValueError("at least four distinct teams are required for identifiable team effects")
    if any(not _key(row.home_team) or not _key(row.away_team) or _key(row.home_team) == _key(row.away_team) for row in rows):
        raise ValueError("each training row must contain two distinct non-empty teams")
    if any(isinstance(row.home_goals, bool) or isinstance(row.away_goals, bool)
           or not isinstance(row.home_goals, int) or not isinstance(row.away_goals, int)
           or row.home_goals < 0 or row.away_goals < 0 for row in rows):
        raise ValueError("goal counts must be non-negative integers")

    mean_goals = sum(row.home_goals + row.away_goals for row in rows) / (2 * len(rows))
    if mean_goals <= 0:
        raise ValueError("training data must contain goals")
    params = [math.log(mean_goals), 0.1] + [0.0] * (2 * len(teams))
    loss, gradient = _objective_gradient(rows, teams, params, float(regularization))
    converged = False
    iterations = 0
    for iterations in range(1, max_iterations + 1):
        norm_sq = sum(value * value for value in gradient)
        if math.sqrt(norm_sq) <= tolerance:
            converged = True
            break
        step = min(1.0, 1.0 / math.sqrt(norm_sq))
        accepted = False
        for _ in range(40):
            candidate = [value - step * grad for value, grad in zip(params, gradient, strict=True)]
            next_loss, next_gradient = _objective_gradient(rows, teams, candidate, float(regularization))
            if math.isfinite(next_loss) and next_loss <= loss - 1e-4 * step * norm_sq:
                params, loss, gradient = candidate, next_loss, next_gradient
                accepted = True
                break
            step *= 0.5
        if not accepted:
            converged = math.sqrt(norm_sq) <= tolerance * 10
            break
    if not converged:
        raise RuntimeError("MODEL-11 unordered snapshot optimizer did not converge")

    team_count = len(teams)
    fingerprint_payload = {
        "source_release_sha256": source_release_sha256.lower(),
        "competition_id": competition,
        "approved_licences": approved,
        "training_match_ids": [row.match_id for row in rows],
        "training_rows": len(rows),
        "model": "model-11-unordered-historical-snapshot-v1",
        "regularization": float(regularization),
    }
    fingerprint = hashlib.sha256(
        json.dumps(fingerprint_payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    return UnorderedHistoricalModel11(
        source_release_sha256=source_release_sha256.lower(),
        dataset_fingerprint=fingerprint,
        competition_id=competition,
        competition_name=rows[0].competition_name,
        intercept=params[0],
        home_advantage=params[1],
        attack=dict(zip(teams, params[2:2 + team_count], strict=True)),
        defence=dict(zip(teams, params[2 + team_count:], strict=True)),
        training_rows=len(rows),
        excluded_unapproved_rows=excluded,
        approved_licences=approved,
        regularization=float(regularization),
        iterations=iterations,
        converged=True,
    )

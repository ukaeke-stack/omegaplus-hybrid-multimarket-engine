"""Governed team attack/defence fitting from chronological training rows.

This stage wraps the existing venue-split, shrinkage expected-goals estimator.
It produces a candidate artifact only: validation, forecasting and production
remain independently gated. No rows at or after the fit cutoff are accepted.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import re
from typing import Sequence

from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.models.expected_goals import (
    ExpectedGoalsModel,
    fit_expected_goals_model,
)

_SHA256 = re.compile(r"[0-9a-f]{64}")


@dataclass(frozen=True, slots=True)
class GovernedExpectedGoalsInputs:
    """Approved training partition and its upstream evidence fingerprints."""

    training_records: tuple[MatchRecord, ...]
    dataset_fingerprint: str
    readiness_audit_fingerprint: str
    fit_cutoff_utc: datetime
    market_scope: str = "over_2_5"
    evaluation_authorized: bool = False
    forecasting_authorized: bool = False
    production_authorized: bool = False


@dataclass(frozen=True, slots=True)
class GovernedExpectedGoalsCandidate:
    """Immutable candidate; fitting does not grant downstream permissions."""

    model: ExpectedGoalsModel
    dataset_fingerprint: str
    readiness_audit_fingerprint: str
    training_fingerprint: str
    fit_cutoff_utc: datetime
    training_rows: int
    fitted_parameter_families: tuple[str, ...] = (
        "competition_goal_priors",
        "venue_split_team_attack",
        "venue_split_team_defence",
    )
    training_authorized: bool = True
    evaluation_authorized: bool = False
    forecasting_authorized: bool = False
    production_authorized: bool = False

    @property
    def artifact_fingerprint(self) -> str:
        """Fingerprint the complete fitted estimator and its frozen training contract."""
        model = self.model
        if not isinstance(model, ExpectedGoalsModel):
            raise ValueError("candidate model must be an ExpectedGoalsModel")
        candidate_cutoff = self.fit_cutoff_utc
        model_cutoff = model.fit_cutoff_utc
        for name, value in (("candidate fit cutoff", candidate_cutoff), ("model fit cutoff", model_cutoff)):
            if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
                raise ValueError(f"{name} must be timezone-aware")
        if candidate_cutoff.astimezone(timezone.utc) != model_cutoff.astimezone(timezone.utc):
            raise ValueError("candidate and fitted model cutoffs do not match")
        if model.training_rows != self.training_rows:
            raise ValueError("candidate and fitted model training row counts do not match")
        _validate_fingerprint(self.dataset_fingerprint, "dataset_fingerprint")
        _validate_fingerprint(self.readiness_audit_fingerprint, "readiness_audit_fingerprint")
        _validate_fingerprint(self.training_fingerprint, "training_fingerprint")
        payload = {
            "schema": "omegaplus-governed-expected-goals-candidate-v1",
            "dataset_fingerprint": self.dataset_fingerprint,
            "readiness_audit_fingerprint": self.readiness_audit_fingerprint,
            "training_fingerprint": self.training_fingerprint,
            "fit_cutoff_utc": self.fit_cutoff_utc.astimezone(timezone.utc).isoformat(),
            "training_rows": self.training_rows,
            "fitted_parameter_families": list(self.fitted_parameter_families),
            "model": {
                "fit_cutoff_utc": model.fit_cutoff_utc.astimezone(timezone.utc).isoformat(),
                "prior_strength": model.prior_strength,
                "global_home_goals": model.global_home_goals,
                "global_away_goals": model.global_away_goals,
                "competition_rates": [
                    [key, values[0], values[1]]
                    for key, values in sorted(model.competition_rates.items())
                ],
                "team_home": [
                    [key[0], key[1], value.matches, value.goals_for, value.goals_against]
                    for key, value in sorted(model.team_home.items())
                ],
                "team_away": [
                    [key[0], key[1], value.matches, value.goals_for, value.goals_against]
                    for key, value in sorted(model.team_away.items())
                ],
                "training_rows": model.training_rows,
            },
        }
        encoded = json.dumps(
            payload, sort_keys=True, separators=(",", ":"),
            ensure_ascii=False, allow_nan=False,
        )
        return hashlib.sha256(encoded.encode("utf-8")).hexdigest()

    def predict(self, *, home_team: str, away_team: str, competition: str) -> dict:
        """Return candidate rates; caller must enforce separate forecast gates."""
        return self.model.predict(
            home_team=home_team, away_team=away_team, competition=competition
        )


def _validate_fingerprint(value: str, name: str) -> str:
    if not isinstance(value, str) or _SHA256.fullmatch(value) is None:
        raise ValueError(f"{name} must be a lowercase SHA-256 fingerprint")
    return value


def _training_fingerprint(records: Sequence[MatchRecord]) -> str:
    rows = []
    for record in records:
        rows.append({
            "match_id": record.match_id,
            "kickoff_utc": record.kickoff_utc.astimezone(timezone.utc).isoformat(),
            "competition": record.competition,
            "home_team": record.home_team,
            "away_team": record.away_team,
            "home_goals": record.home_goals,
            "away_goals": record.away_goals,
            "source": record.source,
        })
    payload = json.dumps(rows, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def fit_governed_expected_goals(
    inputs: GovernedExpectedGoalsInputs,
    *,
    training_authorized: bool = False,
    minimum_rows: int = 100,
    prior_strength: float = 8.0,
) -> GovernedExpectedGoalsCandidate:
    """Fit team venue-split attack/defence rates on an explicitly approved train set.

    Inputs must be unique and chronologically ordered, and every match must
    strictly precede the fit cutoff. The validation/test partitions are not
    accepted by this interface.
    """
    if not isinstance(inputs, GovernedExpectedGoalsInputs):
        raise ValueError("inputs must be GovernedExpectedGoalsInputs")
    if training_authorized is not True:
        raise PermissionError("explicit training_authorized=True approval is required")
    if inputs.market_scope != "over_2_5":
        raise ValueError("team-strength candidate remains scoped to Over 2.5")
    if inputs.evaluation_authorized or inputs.forecasting_authorized or inputs.production_authorized:
        raise ValueError("training inputs contain unexpected downstream authorization")
    dataset_fp = _validate_fingerprint(inputs.dataset_fingerprint, "dataset_fingerprint")
    audit_fp = _validate_fingerprint(
        inputs.readiness_audit_fingerprint, "readiness_audit_fingerprint"
    )
    cutoff = inputs.fit_cutoff_utc
    if not isinstance(cutoff, datetime) or cutoff.tzinfo is None or cutoff.utcoffset() is None:
        raise ValueError("fit_cutoff_utc must be timezone-aware")
    cutoff = cutoff.astimezone(timezone.utc)

    rows = inputs.training_records
    if not isinstance(rows, tuple) or not rows:
        raise ValueError("training_records must be a non-empty tuple")
    if isinstance(minimum_rows, bool) or not isinstance(minimum_rows, int) or minimum_rows < 2:
        raise ValueError("minimum_rows must be an integer >= 2")
    if len(rows) < minimum_rows:
        raise ValueError(f"at least {minimum_rows} training records are required")

    seen: set[str] = set()
    previous: datetime | None = None
    for index, row in enumerate(rows):
        if not isinstance(row, MatchRecord):
            raise ValueError(f"training_records[{index}] must be a MatchRecord")
        if not row.match_id.strip() or row.match_id in seen:
            raise ValueError("training records must have unique non-empty match IDs")
        seen.add(row.match_id)
        kickoff = row.kickoff_utc
        if kickoff.tzinfo is None or kickoff.utcoffset() is None:
            raise ValueError(f"training record {row.match_id} has a naive kickoff")
        kickoff = kickoff.astimezone(timezone.utc)
        if kickoff >= cutoff:
            raise ValueError(f"training record {row.match_id} is not strictly before fit cutoff")
        retrieved_at = row.retrieved_at_utc
        if retrieved_at.tzinfo is None or retrieved_at.utcoffset() is None:
            raise ValueError(f"training record {row.match_id} has a naive retrieval timestamp")
        if retrieved_at.astimezone(timezone.utc) >= cutoff:
            raise ValueError(f"training record {row.match_id} was not available before fit cutoff")
        if previous is not None and kickoff < previous:
            raise ValueError("training records must be chronologically ordered")
        previous = kickoff

    model = fit_expected_goals_model(
        rows, fit_cutoff_utc=cutoff, prior_strength=prior_strength
    )
    return GovernedExpectedGoalsCandidate(
        model=model,
        dataset_fingerprint=dataset_fp,
        readiness_audit_fingerprint=audit_fp,
        training_fingerprint=_training_fingerprint(rows),
        fit_cutoff_utc=cutoff,
        training_rows=len(rows),
    )

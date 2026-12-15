"""Build Dixon-Coles training observations from leakage-audited PIT features.

The rate formula is an intentionally simple geometric blend of venue-specific
team attack and opponent defence summaries. It is a transparent baseline,
not a fitted attack/defence model.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
import math

from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.models.dixon_coles_fit import DixonColesTrainingObservation


def _utc(value: datetime, field: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    return value.astimezone(timezone.utc)


def _summary(features: Mapping[str, object], key: str) -> Mapping[str, object]:
    value = features.get(key)
    if not isinstance(value, Mapping):
        raise ValueError(f"missing point-in-time feature summary: {key}")
    return value


def _positive_rate(summary: Mapping[str, object], field: str, name: str) -> float:
    matches = summary.get("matches")
    value = summary.get(field)
    if isinstance(matches, bool) or not isinstance(matches, int) or matches < 1:
        raise ValueError(f"{name} requires at least one prior venue-specific match")
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a numeric point-in-time rate")
    result = float(value)
    if not math.isfinite(result) or result <= 0:
        raise ValueError(f"{name} must be finite and positive")
    return result


def _verify_provenance(
    row: Mapping[str, object], *, key: str, cutoff: datetime
) -> None:
    provenance = row.get("provenance")
    if not isinstance(provenance, Mapping):
        raise ValueError("feature row lacks provenance mapping")
    entries = provenance.get(key)
    if not isinstance(entries, list) or not entries:
        raise ValueError(f"feature row lacks provenance for {key}")
    for index, entry in enumerate(entries):
        if not isinstance(entry, Mapping):
            raise ValueError(f"{key} provenance entry {index} is invalid")
        for field in ("match_id", "availability_evidence_ref", "source_id", "source_url", "licence_reference"):
            value = entry.get(field)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{key} provenance entry {index} lacks {field}")
        available_text = entry.get("available_at_utc")
        if not isinstance(available_text, str):
            raise ValueError(f"{key} provenance entry {index} lacks available_at_utc")
        try:
            available = datetime.fromisoformat(available_text.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError(f"{key} provenance entry {index} has invalid available_at_utc") from exc
        if _utc(available, f"{key}.available_at_utc") >= cutoff:
            raise ValueError(f"{key} provenance includes information unavailable at target kickoff")


def build_dixon_coles_rate_observations(
    feature_rows: Sequence[Mapping[str, object]],
    labels: Sequence[MatchRecord],
    *,
    fit_cutoff_utc: datetime,
) -> list[DixonColesTrainingObservation]:
    """Pair target labels with per-target PIT feature rows and derive expected goals.

    Uses geometric means:
      home rate = sqrt(home venue attack * away venue goals conceded)
      away rate = sqrt(away venue attack * home venue goals conceded)

    Only strictly pre-kickoff feature provenance is accepted. The target
    MatchRecord contributes labels and kickoff identity only, never predictors.
    Rows without sufficient venue history fail closed rather than receiving
    fabricated league-average fallbacks.
    """
    cutoff = _utc(fit_cutoff_utc, "fit_cutoff_utc")
    if not isinstance(feature_rows, Sequence) or isinstance(feature_rows, (str, bytes)):
        raise ValueError("feature_rows must be a sequence")
    if not isinstance(labels, Sequence) or isinstance(labels, (str, bytes)):
        raise ValueError("labels must be a sequence")
    label_by_id: dict[str, MatchRecord] = {}
    for label in labels:
        if not isinstance(label, MatchRecord):
            raise ValueError("labels must contain MatchRecord values")
        if label.match_id in label_by_id:
            raise ValueError(f"duplicate label match_id: {label.match_id}")
        label_by_id[label.match_id] = label

    seen: set[str] = set()
    observations: list[DixonColesTrainingObservation] = []
    for index, row in enumerate(feature_rows):
        if not isinstance(row, Mapping):
            raise ValueError(f"feature_rows[{index}] must be a mapping")
        match_id = row.get("target_match_id")
        if not isinstance(match_id, str) or not match_id.strip() or match_id in seen:
            raise ValueError("feature rows must have unique non-empty target_match_id values")
        seen.add(match_id)
        label = label_by_id.get(match_id)
        if label is None:
            raise ValueError(f"missing verified target label for {match_id}")
        kickoff = _utc(label.kickoff_utc, f"label kickoff[{match_id}]")
        if kickoff >= cutoff:
            raise ValueError(f"target {match_id} is not strictly before fit cutoff")
        row_kickoff = row.get("target_kickoff_utc")
        if not isinstance(row_kickoff, str):
            raise ValueError(f"feature row {match_id} lacks target_kickoff_utc")
        try:
            assembled_kickoff = datetime.fromisoformat(row_kickoff.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError(f"feature row {match_id} has invalid target_kickoff_utc") from exc
        if _utc(assembled_kickoff, f"feature kickoff[{match_id}]") != kickoff:
            raise ValueError(f"feature and label kickoff mismatch for {match_id}")
        if row.get("feature_version") != "historical-pit-assembly-v1":
            raise ValueError(f"unsupported feature version for {match_id}")
        features = row.get("features")
        if not isinstance(features, Mapping):
            raise ValueError(f"feature row {match_id} lacks features mapping")
        home_at_home = _summary(features, "home_team_at_home")
        away_away = _summary(features, "away_team_away")
        _verify_provenance(row, key="home_team_at_home", cutoff=kickoff)
        _verify_provenance(row, key="away_team_away", cutoff=kickoff)

        home_attack = _positive_rate(home_at_home, "goals_for_avg", "home attack")
        home_defence = _positive_rate(home_at_home, "goals_against_avg", "home defence")
        away_attack = _positive_rate(away_away, "goals_for_avg", "away attack")
        away_defence = _positive_rate(away_away, "goals_against_avg", "away defence")
        home_rate = math.sqrt(home_attack * away_defence)
        away_rate = math.sqrt(away_attack * home_defence)
        if not all(math.isfinite(rate) and 0 < rate <= 100 for rate in (home_rate, away_rate)):
            raise ValueError(f"derived expected-goals rate is outside (0, 100] for {match_id}")
        observations.append(DixonColesTrainingObservation(
            kickoff_utc=kickoff,
            home_goals=label.home_goals,
            away_goals=label.away_goals,
            home_expected_goals=home_rate,
            away_expected_goals=away_rate,
        ))
    if not observations:
        raise ValueError("no Dixon-Coles training observations could be built")
    return observations

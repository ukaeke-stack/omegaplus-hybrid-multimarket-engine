"""Compose rights-gated historical features with the market input contract."""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime

from omegaplus_engine.data.schema_v2 import CanonicalMatchV2
from omegaplus_engine.data.historical_eligibility import build_historical_eligibility_manifest
from omegaplus_engine.features.historical_aggregation import aggregate_over_2_5_inputs
from omegaplus_engine.features.market_inputs import validate_market_feature_inputs


def build_over_2_5_historical_inputs(
    records: Sequence[CanonicalMatchV2],
    *,
    target_match_id: str,
    competition_id: str,
    home_team_id: str,
    away_team_id: str,
    team_id_by_name: Mapping[str, str],
    prediction_at: datetime,
    available_at_by_match_id: Mapping[str, datetime],
    availability_evidence_by_match_id: Mapping[str, str],
    commercially_approved_match_ids: set[str] | frozenset[str],
    team_window: int = 5,
    competition_window: int = 50,
) -> dict[str, object]:
    """Aggregate eligible history and validate the exact Over 2.5 contract.

    Canonical team names are resolved through an explicit governed identity
    map. Rights decisions and availability evidence remain caller-supplied.
    Structural validity never implies production readiness.
    """
    eligibility_manifest = build_historical_eligibility_manifest(
        records,
        dataset_cutoff=prediction_at,
        available_at_by_match_id=available_at_by_match_id,
        availability_evidence_by_match_id=availability_evidence_by_match_id,
        commercially_approved_match_ids=commercially_approved_match_ids,
        team_id_by_name=team_id_by_name,
    )
    eligible_ids = {
        entry["match_id"]
        for entry in eligibility_manifest["entries"]
        if entry["eligible_for_point_in_time_feature_history"]
    }
    eligible_records = [row for row in records if row.match_id in eligible_ids]
    aggregation = aggregate_over_2_5_inputs(
        eligible_records,
        target_match_id=target_match_id,
        competition_id=competition_id,
        home_team_id=home_team_id,
        away_team_id=away_team_id,
        team_id_by_name=team_id_by_name,
        prediction_at=prediction_at,
        available_at_by_match_id=available_at_by_match_id,
        availability_evidence_by_match_id=availability_evidence_by_match_id,
        commercially_approved_match_ids=commercially_approved_match_ids,
        team_window=team_window,
        competition_window=competition_window,
    )
    validation = validate_market_feature_inputs(
        "over_2_5",
        aggregation["features"],
        target_match_id=target_match_id,
        home_team_id=home_team_id,
        away_team_id=away_team_id,
        competition_id=competition_id,
    )
    valid = bool(aggregation["valid"] and validation["valid"])
    return {
        "pipeline_version": "over-2-5-historical-inputs-v2",
        "market_id": "over_2_5",
        "target_match_id": target_match_id,
        "competition_id": competition_id,
        "prediction_at_utc": aggregation["prediction_at_utc"],
        "valid": valid,
        "production_ready": False,
        "historical_eligibility_manifest": eligibility_manifest,
        "aggregation": aggregation,
        "market_input_validation": validation,
    }

"""Governed bridge from the audited scoreline dataset to Dixon-Coles rate inputs.

This stage assembles train-split observations only. It does not estimate rho,
fit team strengths, evaluate predictions, or authorize forecasting/production.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from omegaplus_engine.data.source_registry import DataSource, require_source_permission
from dataclasses import dataclass
from datetime import datetime, timezone
import re

from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.data.schema_v2 import CanonicalMatchV2
from omegaplus_engine.models.dixon_coles_fit import DixonColesTrainingObservation
from omegaplus_engine.models.dixon_coles_rates import build_dixon_coles_rate_observations

_SHA256 = re.compile(r"[0-9a-f]{64}")
_DATASET_SCHEMA = "omegaplus-dixon-coles-scoreline-training-dataset-v1"
_AUDIT_SCHEMA = "omegaplus-dixon-coles-readiness-audit-v1"
_FEATURE_VERSION = "historical-pit-assembly-v1"


@dataclass(frozen=True, slots=True)
class GovernedDixonColesTrainingInputs:
    observations: tuple[DixonColesTrainingObservation, ...]
    dataset_fingerprint: str
    readiness_audit_fingerprint: str
    fit_cutoff_utc: datetime
    source_example_count: int
    training_match_ids: tuple[str, ...]
    row_sources: Mapping[str, str]
    source_registry: Mapping[str, DataSource]
    market_scope: str = "over_2_5"
    training_authorized: bool = False
    evaluation_authorized: bool = False
    forecasting_authorized: bool = False
    production_authorized: bool = False


def _utc(value: object, field: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be a timezone-aware datetime")
    return value.astimezone(timezone.utc)


def _fingerprint(value: object, field: str) -> str:
    if not isinstance(value, str) or _SHA256.fullmatch(value) is None:
        raise ValueError(f"{field} must be a lowercase SHA-256 fingerprint")
    return value


def build_governed_dixon_coles_training_inputs(
    dataset: Mapping[str, object],
    readiness_audit: Mapping[str, object],
    canonical_records: Sequence[CanonicalMatchV2],
    *,
    fit_cutoff_utc: datetime,
    source_registry: Mapping[str, DataSource],
) -> GovernedDixonColesTrainingInputs:
    """Convert only audited train examples into point-in-time rate observations.

    The readiness artifact must match the exact dataset fingerprint and report
    no structural blockers. Only the training split is read; validation and
    test data are deliberately inaccessible to this function.
    """
    cutoff = _utc(fit_cutoff_utc, "fit_cutoff_utc")
    if not isinstance(source_registry, Mapping):
        raise PermissionError("source_registry is required for Dixon-Coles training input construction")
    if not isinstance(dataset, Mapping):
        raise ValueError("dataset must be a mapping")
    if dataset.get("dataset_schema") != _DATASET_SCHEMA:
        raise ValueError("unsupported Dixon-Coles scoreline dataset schema")
    if dataset.get("model_target") != "dixon_coles_full_time_scoreline":
        raise ValueError("unsupported Dixon-Coles model target")
    if dataset.get("market_scope") != "over_2_5":
        raise ValueError("training inputs must remain scoped to Over 2.5")
    dataset_fp = _fingerprint(dataset.get("dataset_fingerprint"), "dataset_fingerprint")

    if not isinstance(readiness_audit, Mapping):
        raise ValueError("readiness_audit must be a mapping")
    if readiness_audit.get("audit_schema") != _AUDIT_SCHEMA:
        raise ValueError("unsupported readiness audit schema")
    audit_dataset_fp = _fingerprint(
        readiness_audit.get("dataset_fingerprint"), "readiness dataset_fingerprint"
    )
    audit_fp = _fingerprint(
        readiness_audit.get("audit_fingerprint"), "audit_fingerprint"
    )
    if audit_dataset_fp != dataset_fp:
        raise ValueError("readiness audit belongs to a different dataset fingerprint")
    if readiness_audit.get("readiness_status") != "structurally_ready_for_governed_review":
        raise ValueError("dataset readiness audit is blocked or not ready for governed review")
    blockers = readiness_audit.get("blockers")
    if not isinstance(blockers, list) or blockers:
        raise ValueError("readiness audit must contain an empty blockers list")

    if not isinstance(canonical_records, Sequence) or isinstance(canonical_records, (str, bytes)):
        raise ValueError("canonical_records must be a sequence")
    by_id: dict[str, CanonicalMatchV2] = {}
    for record in canonical_records:
        if not isinstance(record, CanonicalMatchV2):
            raise ValueError("canonical_records must contain CanonicalMatchV2 rows only")
        if record.match_id in by_id:
            raise ValueError(f"duplicate canonical match ID: {record.match_id}")
        by_id[record.match_id] = record

    splits = dataset.get("splits")
    if not isinstance(splits, Mapping):
        raise ValueError("dataset splits must be a mapping")
    train_rows = splits.get("train")
    if not isinstance(train_rows, list) or not train_rows:
        raise ValueError("dataset train split must be a non-empty list")

    feature_rows: list[dict[str, object]] = []
    labels: list[MatchRecord] = []
    seen: set[str] = set()
    row_sources: dict[str, str] = {}
    for index, example in enumerate(train_rows):
        if not isinstance(example, Mapping):
            raise ValueError(f"train example {index} must be a mapping")
        match_id = example.get("target_match_id")
        if not isinstance(match_id, str) or not match_id.strip() or match_id in seen:
            raise ValueError("train examples must have unique non-empty target IDs")
        seen.add(match_id)
        record = by_id.get(match_id)
        if record is None:
            raise ValueError(f"train target {match_id} is absent from canonical records")
        source_id = record.upstream_source
        source = source_registry.get(source_id)
        if not isinstance(source, DataSource) or source.source_id != source_id:
            raise PermissionError(f"Dixon-Coles training source {source_id!r} is missing or mismatched in the source registry")
        require_source_permission(source, "model_training")
        row_sources[match_id] = source_id
        if record.date_precision != "timestamp" or record.kickoff_utc is None:
            raise ValueError(f"canonical target {match_id} lacks a verified kickoff")
        kickoff = _utc(record.kickoff_utc, f"canonical kickoff[{match_id}]")
        if kickoff >= cutoff:
            raise ValueError(f"train target {match_id} is not strictly before fit cutoff")
        if example.get("target_kickoff_utc") != kickoff.isoformat().replace("+00:00", "Z"):
            # Accept equivalent ISO-8601 UTC representations, but never a different instant.
            from datetime import datetime as _datetime
            raw = example.get("target_kickoff_utc")
            if not isinstance(raw, str):
                raise ValueError(f"train target {match_id} has invalid kickoff")
            try:
                parsed = _datetime.fromisoformat(raw.replace("Z", "+00:00"))
            except ValueError as exc:
                raise ValueError(f"train target {match_id} has invalid kickoff") from exc
            if _utc(parsed, f"dataset kickoff[{match_id}]") != kickoff:
                raise ValueError(f"dataset kickoff conflicts with canonical target {match_id}")

        target = example.get("target")
        if not isinstance(target, Mapping):
            raise ValueError(f"train target {match_id} lacks scoreline target")
        score = (target.get("home_goals"), target.get("away_goals"))
        if score != (record.home_goals, record.away_goals):
            raise ValueError(f"train scoreline conflicts with canonical target {match_id}")

        feature_version = example.get("feature_version")
        if feature_version != _FEATURE_VERSION:
            raise ValueError(
                f"train target {match_id} uses unsupported feature_version; "
                f"expected {_FEATURE_VERSION}"
            )
        features = example.get("features")
        provenance = example.get("feature_provenance")
        label_provenance = example.get("label_provenance")
        if not isinstance(features, Mapping) or not isinstance(provenance, Mapping):
            raise ValueError(f"train target {match_id} lacks features or feature provenance")
        if not isinstance(label_provenance, Mapping):
            raise ValueError(f"train target {match_id} lacks label provenance")
        if (
            label_provenance.get("source_id") != record.upstream_source
            or label_provenance.get("source_url") != record.upstream_source_url
            or label_provenance.get("licence_reference") != record.upstream_licence
        ):
            raise ValueError(f"train label provenance conflicts with canonical target {match_id}")
        evidence = label_provenance.get("availability_evidence_ref")
        if not isinstance(evidence, str) or not evidence.strip():
            raise ValueError(f"train target {match_id} lacks label availability evidence")
        available_text = label_provenance.get("available_at_utc")
        if not isinstance(available_text, str):
            raise ValueError(f"train target {match_id} lacks label availability timestamp")
        from datetime import datetime as _datetime
        try:
            available = _datetime.fromisoformat(available_text.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError(f"train target {match_id} has invalid label availability timestamp") from exc
        available_utc = _utc(available, f"label availability[{match_id}]")
        if available_utc < kickoff:
            raise ValueError(f"train target {match_id} label availability precedes kickoff")

        feature_rows.append({
            "target_match_id": match_id,
            "target_kickoff_utc": kickoff.isoformat().replace("+00:00", "Z"),
            "feature_version": feature_version,
            "features": dict(features),
            "provenance": dict(provenance),
        })
        labels.append(MatchRecord(
            match_id=match_id,
            kickoff_utc=kickoff,
            competition=record.competition_name,
            home_team=record.home_team,
            away_team=record.away_team,
            home_goals=record.home_goals,
            away_goals=record.away_goals,
            source=record.source,
            retrieved_at_utc=record.retrieved_at_utc,
        ))

    observations = build_dixon_coles_rate_observations(
        feature_rows, labels, fit_cutoff_utc=cutoff
    )
    return GovernedDixonColesTrainingInputs(
        observations=tuple(observations),
        dataset_fingerprint=dataset_fp,
        readiness_audit_fingerprint=audit_fp,
        fit_cutoff_utc=cutoff,
        source_example_count=len(train_rows),
        training_match_ids=tuple(example["target_match_id"] for example in train_rows),
        row_sources=row_sources,
        source_registry=source_registry,
    )

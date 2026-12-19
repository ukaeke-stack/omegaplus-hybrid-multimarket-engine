"""Artifact-verifying executor for prospective Over 2.5 shadow forecasts.

This is an operator-invoked research shadow path. It does not fetch providers,
schedule work, promote models, deploy production models, or place wagers.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import json
import math
from pathlib import Path
from typing import Mapping

from omegaplus_engine.data.persistent_snapshot import load_verified_snapshot
from omegaplus_engine.data.schema_v2 import CanonicalMatchV2
from omegaplus_engine.data.source_registry import DataSource, require_source_permission
from omegaplus_engine.models.artifacts import verify_research_model_artifact
from omegaplus_engine.strategy.runner import DecayedGoalRateModel, _WeightedStats
from omegaplus_engine.validation.fixture_run_ledger import FixtureRunLedger, _fixture_fingerprint
from omegaplus_engine.validation.fixture_run_planner import ELIGIBLE_STATUSES
from omegaplus_engine.validation.shadow_ledger import Over25ShadowLedger
from omegaplus_engine.validation.shadow_operations import ShadowOperationsJournal, issue_shadow_forecast


def _aware(value: datetime, name: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name} must be timezone-aware")
    return value.astimezone(timezone.utc)


def _parse_utc(value: str, name: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} is missing")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"{name} is not a valid ISO timestamp") from exc
    return _aware(parsed, name)


def _model_digest(path: str | Path) -> str:
    envelope = json.loads(Path(path).read_text(encoding="utf-8"))
    payload = envelope["payload"]
    canonical = (json.dumps(payload, sort_keys=True, separators=(",", ":"),
                            ensure_ascii=False, allow_nan=False) + "\n").encode("utf-8")
    digest = hashlib.sha256(canonical).hexdigest()
    if digest != envelope.get("artifact_sha256"):
        raise ValueError("model artifact digest changed during execution")
    return digest


def _restore_decayed_model(payload: dict) -> DecayedGoalRateModel:
    model = payload.get("model")
    if not isinstance(model, dict) or model.get("family") not in {"poisson_decay", "dixon_coles_decay"}:
        raise ValueError("executor supports only persisted Poisson/Dixon-Coles decay artifacts")
    p = model.get("parameters")
    if not isinstance(p, dict):
        raise ValueError("decayed model parameters are missing")

    def restore_stats(rows, label):
        if not isinstance(rows, list):
            raise ValueError(f"{label} must be a list")
        result = {}
        for item in rows:
            if not isinstance(item, dict):
                raise ValueError(f"{label} contains an invalid row")
            key = (str(item.get("competition", "")).strip().casefold(),
                   str(item.get("team", "")).strip().casefold())
            if not all(key) or key in result:
                raise ValueError(f"{label} contains an empty or duplicate key")
            values = (item.get("weight"), item.get("goals_for"), item.get("goals_against"))
            if any(isinstance(v, bool) or not isinstance(v, (int, float))
                   or not math.isfinite(float(v)) or float(v) < 0 for v in values):
                raise ValueError(f"{label} contains invalid statistics")
            result[key] = _WeightedStats(*(float(v) for v in values))
        return result

    cutoff = _parse_utc(p.get("fit_cutoff_utc"), "model fit cutoff")
    half_life = p.get("half_life_days")
    prior = p.get("prior_strength")
    rho = p.get("rho")
    home_rate, away_rate = p.get("global_home_rate"), p.get("global_away_rate")
    rows = p.get("training_rows")
    for name, value in (("half_life_days", half_life), ("prior_strength", prior),
                        ("global_home_rate", home_rate), ("global_away_rate", away_rate)):
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)) or float(value) <= 0:
            raise ValueError(f"invalid {name} in model artifact")
    if isinstance(rho, bool) or not isinstance(rho, (int, float)) or not math.isfinite(float(rho)) or not -0.2 <= float(rho) <= 0.2:
        raise ValueError("invalid Dixon-Coles rho in model artifact")
    if (model["family"] == "poisson_decay" and float(rho) != 0.0) or (model["family"] == "dixon_coles_decay" and float(rho) == 0.0):
        raise ValueError("model family and Dixon-Coles rho disagree")
    if isinstance(rows, bool) or not isinstance(rows, int) or rows <= 0:
        raise ValueError("model training row count is invalid")

    raw_comp = p.get("competition_rates")
    if not isinstance(raw_comp, list):
        raise ValueError("competition rates are missing")
    comp_rates = {}
    for item in raw_comp:
        key = str(item.get("competition", "")).strip().casefold()
        h, a = item.get("home_rate"), item.get("away_rate")
        if not key or key in comp_rates:
            raise ValueError("competition rates contain an empty or duplicate key")
        if any(isinstance(v, bool) or not isinstance(v, (int, float))
               or not math.isfinite(float(v)) or float(v) <= 0 for v in (h, a)):
            raise ValueError("competition rates contain invalid values")
        comp_rates[key] = (float(h), float(a))
    return DecayedGoalRateModel(
        fit_cutoff_utc=cutoff, half_life_days=float(half_life), prior_strength=float(prior),
        rho=float(rho), global_home_rate=float(home_rate), global_away_rate=float(away_rate),
        competition_rates=comp_rates,
        home_stats=restore_stats(p.get("home_stats"), "home_stats"),
        away_stats=restore_stats(p.get("away_stats"), "away_stats"),
        training_rows=rows,
    )


def execute_claimed_shadow_run(
    *,
    claim_id: str,
    fixture: CanonicalMatchV2,
    current_provider_status: str,
    source_registry: Mapping[str, DataSource],
    model_artifact_path: str | Path,
    dataset_snapshot_path: str | Path,
    fixture_run_ledger: FixtureRunLedger,
    shadow_ledger: Over25ShadowLedger,
    operations_journal: ShadowOperationsJournal,
    run_id: str,
    now_utc: datetime,
    maximum_feed_age: timedelta,
    maximum_model_age: timedelta,
    minimum_lead: timedelta = timedelta(minutes=5),
    attempt: int = 1,
) -> dict[str, object]:
    """Verify every persisted input, then issue exactly one Over 2.5 shadow forecast."""
    now = _aware(now_utc, "now_utc")
    if not isinstance(run_id, str) or not run_id.strip():
        raise ValueError("run_id must be non-empty")
    if not isinstance(maximum_feed_age, timedelta) or maximum_feed_age <= timedelta(0):
        raise ValueError("maximum_feed_age must be positive")
    if not isinstance(maximum_model_age, timedelta) or maximum_model_age <= timedelta(0):
        raise ValueError("maximum_model_age must be positive")
    if not isinstance(minimum_lead, timedelta) or minimum_lead < timedelta(0):
        raise ValueError("minimum_lead must be non-negative")

    claim = fixture_run_ledger.get_claim(claim_id)
    if claim.get("fixture_id") != fixture.match_id or claim.get("competition_id") != fixture.competition_id:
        raise ValueError("fixture identity does not match the durable claim")
    if claim.get("source_id") != fixture.source:
        raise ValueError("fixture source does not match the durable claim")
    if fixture.kickoff_utc is None:
        raise ValueError("fixture kickoff is missing")
    claimed_kickoff = _parse_utc(claim.get("kickoff_utc"), "claim kickoff")
    if _aware(fixture.kickoff_utc, "fixture kickoff") != claimed_kickoff:
        raise ValueError("fixture kickoff does not match the durable claim")
    if _fixture_fingerprint(fixture) != claim.get("fixture_fingerprint"):
        raise ValueError("fixture fingerprint changed after the claim")
    if fixture.date_precision != "timestamp" or fixture.kickoff_utc is None:
        raise ValueError("timestamp-precision kickoff is required")
    kickoff = _aware(fixture.kickoff_utc, "fixture kickoff")
    if kickoff <= now or kickoff < now + minimum_lead:
        raise ValueError("fixture has started or is inside the minimum lead time")
    status = current_provider_status.strip().casefold() if isinstance(current_provider_status, str) else ""
    if status not in ELIGIBLE_STATUSES:
        raise ValueError("fixture is no longer confirmed scheduled/not-started")
    observed = _aware(fixture.retrieved_at_utc, "fixture retrieved_at_utc")
    if observed > now or now - observed > maximum_feed_age:
        raise ValueError("fixture feed is future-dated or stale")
    source = source_registry.get(fixture.source)
    if source is None or source.source_id != fixture.source:
        raise PermissionError("fixture source is not present in the supplied source registry")
    require_source_permission(source, "acquisition")

    # Verify both immutable artifacts from disk; no caller-supplied booleans are trusted.
    model_payload = verify_research_model_artifact(model_artifact_path)
    model_sha = _model_digest(model_artifact_path)
    provenance = model_payload["training_provenance"]
    model = _restore_decayed_model(model_payload)
    if model_payload["lifecycle_status"] != "research_only":
        raise PermissionError("only research_only model artifacts may enter shadow execution")
    if model_payload["promotion_eligible"] is not False or model_payload["deployment_authorized"] is not False:
        raise PermissionError("model artifact lifecycle flags are unsafe")
    if model.fit_cutoff_utc > now or now - model.fit_cutoff_utc > maximum_model_age:
        raise ValueError("model fit cutoff is future-dated or too old")

    snapshot, approvals = load_verified_snapshot(dataset_snapshot_path)
    if provenance.get("dataset_sha256") != snapshot.content_sha256:
        raise ValueError("model training dataset digest does not match verified snapshot")
    if provenance.get("dataset_record_count") != snapshot.record_count:
        raise ValueError("model training row provenance count does not match verified snapshot")
    if provenance.get("dataset_schema_version") != snapshot.schema_version:
        raise ValueError("model training dataset schema does not match verified snapshot")
    if tuple(sorted(provenance.get("source_ids", ()))) != tuple(sorted(snapshot.source_ids)):
        raise ValueError("model training source set does not match verified snapshot")
    if dict(provenance.get("source_approval_references", ())) != approvals:
        raise ValueError("model approval references do not match the persisted dataset manifest")
    if not set(snapshot.source_ids).issubset(source_registry):
        raise PermissionError("one or more training sources are absent from the supplied source registry")
    for source_id in snapshot.source_ids:
        require_source_permission(source_registry[source_id], "model_training")
    snapshot_created = _parse_utc(snapshot.created_at_utc, "snapshot created_at_utc")
    if provenance.get("dataset_created_at_utc") != snapshot.created_at_utc:
        raise ValueError("model dataset creation timestamp does not match verified snapshot")
    if snapshot_created > model.fit_cutoff_utc:
        raise ValueError("verified dataset snapshot was created after the model fit cutoff")
    if provenance.get("model_family") != model_payload["model"]["family"]:
        raise ValueError("model family provenance mismatch")

    prediction = model.predict(
        home_team=fixture.home_team, away_team=fixture.away_team,
        competition=fixture.competition_name,
    )
    probability = prediction.get("over_2_5_probability")
    if isinstance(probability, bool) or not isinstance(probability, (int, float)) or not math.isfinite(float(probability)) or not 0 <= float(probability) <= 1:
        raise ValueError("model did not produce a valid Over 2.5 probability")

    # The intent lives beside the durable claim. It makes retries deterministic
    # even though the forecast ledger and operations journal are separate stores.
    intent_payload = {
        "claim_id": claim_id, "run_id": run_id, "fixture_id": fixture.match_id,
        "competition_id": fixture.competition_id, "kickoff_utc": kickoff.isoformat(),
        "market": "over_2_5_goals", "probability": float(probability),
        "model_sha256": model_sha, "dataset_sha256": snapshot.content_sha256,
    }
    intent_encoded = json.dumps(intent_payload, sort_keys=True, separators=(",", ":"), allow_nan=False)
    intent_sha = hashlib.sha256(intent_encoded.encode("utf-8")).hexdigest()
    fixture_run_ledger.record_execution_intent(claim_id, intent_sha, now)

    receipt = fixture_run_ledger.get_execution_receipt(claim_id)
    if receipt is not None:
        for key, expected in (
            ("model_sha256", model_sha), ("dataset_sha256", snapshot.content_sha256),
            ("over25_probability", float(probability)),
        ):
            if receipt.get(key) != expected:
                raise ValueError("stored execution receipt does not match verified inputs")
        persisted_forecast = shadow_ledger.get_forecast_for_fixture(fixture.match_id)
        if persisted_forecast is None or persisted_forecast.get("forecast_id") != receipt.get("forecast_id"):
            raise ValueError("execution receipt does not resolve to its persisted forecast")
        if any(persisted_forecast.get(key) != expected for key, expected in (
            ("competition_id", fixture.competition_id),
            ("kickoff_utc", kickoff.isoformat().replace("+00:00", "Z")),
            ("over25_probability", float(probability)), ("model_sha256", model_sha),
            ("dataset_sha256", snapshot.content_sha256),
        )):
            raise ValueError("persisted forecast conflicts with its execution receipt")
        return {
            "forecast_id": receipt["forecast_id"], "claim_id": claim_id,
            "fixture_id": fixture.match_id, "market": "over_2_5_goals",
            "probability": float(probability), "model_sha256": model_sha,
            "dataset_sha256": snapshot.content_sha256,
            "lifecycle_status": "research_only", "status": "shadow_forecast_recovered",
        }

    existing = shadow_ledger.get_forecast_for_fixture(fixture.match_id)
    if existing is not None:
        expected = {
            "competition_id": fixture.competition_id, "kickoff_utc": kickoff.isoformat().replace("+00:00", "Z"),
            "over25_probability": float(probability), "model_sha256": model_sha,
            "dataset_sha256": snapshot.content_sha256, "market": "over_2_5_goals",
        }
        if any(existing.get(key) != value for key, value in expected.items()):
            raise ValueError("existing forecast conflicts with the verified execution intent")
        forecast_id = existing["forecast_id"]
    else:
        forecast_id = issue_shadow_forecast(
            shadow_ledger, operations_journal, run_id=run_id, source=source,
            fixture_id=fixture.match_id, competition_id=fixture.competition_id,
            kickoff_utc=kickoff, issued_at_utc=now, data_observed_at_utc=observed,
            maximum_data_age=maximum_feed_age, over25_probability=float(probability),
            model_sha256=model_sha, dataset_sha256=snapshot.content_sha256,
            model_lifecycle="research_only", model_artifact_verified=True,
            dataset_snapshot_verified=True, attempt=attempt,
        )

    fixture_run_ledger.record_execution_receipt(
        claim_id=claim_id, forecast_id=forecast_id, model_sha256=model_sha,
        dataset_sha256=snapshot.content_sha256, over25_probability=float(probability),
        recorded_at_utc=now,
    )
    return {
        "forecast_id": forecast_id, "claim_id": claim_id, "fixture_id": fixture.match_id,
        "market": "over_2_5_goals", "probability": float(probability),
        "model_sha256": model_sha, "dataset_sha256": snapshot.content_sha256,
        "lifecycle_status": "research_only", "status": "shadow_forecast_recorded",
    }

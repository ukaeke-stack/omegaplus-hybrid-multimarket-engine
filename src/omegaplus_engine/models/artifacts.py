"""Deterministic, integrity-checked research model artifacts."""
from __future__ import annotations
import hashlib, json, os, re, tempfile
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from typing import Any
from omegaplus_engine.models.expected_goals import ExpectedGoalsModel
from omegaplus_engine.models.serialization import model_to_dict
from omegaplus_engine.models.verified_training import VerifiedTrainingRun
from omegaplus_engine.strategy.runner import DecayedGoalRateModel

ARTIFACT_SCHEMA = "omegaplus-research-model-artifact-v1"

def _model_payload(model):
    if isinstance(model, ExpectedGoalsModel):
        return {"family": "expected_goals", "parameters": model_to_dict(model)}
    if isinstance(model, DecayedGoalRateModel):
        def stats(values):
            return [{"competition": k[0], "team": k[1], **asdict(v)} for k, v in sorted(values.items())]
        return {"family": "dixon_coles_decay" if model.rho else "poisson_decay", "parameters": {
            "fit_cutoff_utc": model.fit_cutoff_utc.isoformat(), "half_life_days": model.half_life_days,
            "prior_strength": model.prior_strength, "rho": model.rho,
            "global_home_rate": model.global_home_rate, "global_away_rate": model.global_away_rate,
            "competition_rates": [{"competition": k, "home_rate": v[0], "away_rate": v[1]} for k, v in sorted(model.competition_rates.items())],
            "home_stats": stats(model.home_stats), "away_stats": stats(model.away_stats),
            "training_rows": model.training_rows}}
    raise TypeError("unsupported model type")

def _canonical_bytes(value):
    return (json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False) + "\n").encode()

def create_research_model_artifact(run: VerifiedTrainingRun, path: str | Path) -> dict[str, str]:
    if not isinstance(run, VerifiedTrainingRun):
        raise TypeError("run must be a VerifiedTrainingRun")
    provenance = asdict(run.provenance)
    required = ("dataset_sha256", "dataset_schema_version", "fit_cutoff_utc", "model_family", "code_version")
    if any(not isinstance(provenance.get(k), str) or not provenance[k].strip() for k in required):
        raise ValueError("training provenance is incomplete")
    if provenance["code_version"] == "unversioned":
        raise ValueError("a concrete code_version is required for reproducible artifacts")
    count = provenance.get("dataset_record_count")
    if isinstance(count, bool) or not isinstance(count, int) or count <= 0:
        raise ValueError("invalid dataset record count")
    if not re.fullmatch(r"[0-9a-f]{64}", provenance["dataset_sha256"]):
        raise ValueError("dataset digest must be a lowercase SHA-256")
    for field in ("dataset_created_at_utc", "fit_cutoff_utc"):
        try:
            timestamp = datetime.fromisoformat(provenance[field].replace("Z", "+00:00"))
        except (KeyError, AttributeError, TypeError, ValueError) as exc:
            raise ValueError(f"{field} must be a valid ISO-8601 timestamp") from exc
        if timestamp.tzinfo is None or timestamp.utcoffset() is None:
            raise ValueError(f"{field} must include a timezone")
    source_ids = provenance.get("source_ids")
    if (
        not isinstance(source_ids, tuple) or not source_ids
        or any(not isinstance(source, str) or not source.strip() for source in source_ids)
        or len(source_ids) != len(set(source_ids))
    ):
        raise ValueError("invalid or duplicate source identifiers")
    approvals = provenance.get("source_approval_references")
    if (
        not isinstance(approvals, tuple)
        or any(
            not isinstance(pair, tuple) or len(pair) != 2
            or any(not isinstance(value, str) or not value.strip() for value in pair)
            for pair in approvals
        )
        or len({pair[0] for pair in approvals}) != len(approvals)
        or {pair[0] for pair in approvals} != set(source_ids)
    ):
        raise ValueError("source approvals do not match source identifiers")
    reconciliation_source = provenance.get("reconciliation_reference_source")
    reconciliation_sources = provenance.get("reconciliation_sources")
    if (
        not isinstance(reconciliation_source, str) or not reconciliation_source.strip()
        or not isinstance(reconciliation_sources, tuple) or not reconciliation_sources
        or any(not isinstance(source, str) or not source.strip() for source in reconciliation_sources)
        or len(reconciliation_sources) != len(set(reconciliation_sources))
        or reconciliation_source not in reconciliation_sources
        or not set(source_ids).issubset(reconciliation_sources)
    ):
        raise ValueError("invalid reconciliation provenance")
    model = _model_payload(run.model)
    if model["family"] != provenance["model_family"]:
        raise ValueError("model family does not match training provenance")
    training_rows = model["parameters"].get("training_rows")
    if (
        isinstance(training_rows, bool) or not isinstance(training_rows, int)
        or training_rows <= 0 or training_rows > count
    ):
        raise ValueError("model training row count is inconsistent with verified dataset")
    payload = {"artifact_schema": ARTIFACT_SCHEMA, "lifecycle_status": "research_only",
        "promotion_eligible": False, "deployment_authorized": False,
        "training_provenance": provenance, "model": model}
    digest = hashlib.sha256(_canonical_bytes(payload)).hexdigest()
    encoded = _canonical_bytes({"payload": payload, "artifact_sha256": digest})
    destination = Path(path); destination.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=".omegaplus-model-", dir=destination.parent)
    temporary = Path(name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(encoded); handle.flush(); os.fsync(handle.fileno())
        try:
            os.link(temporary, destination)
        except FileExistsError:
            raise FileExistsError(f"refusing to overwrite model artifact: {destination}") from None
        dfd = os.open(destination.parent, os.O_RDONLY)
        try: os.fsync(dfd)
        finally: os.close(dfd)
    finally:
        temporary.unlink(missing_ok=True)
    return {"path": str(destination), "artifact_sha256": digest, "lifecycle_status": "research_only"}

def verify_research_model_artifact(path: str | Path) -> dict[str, Any]:
    try: envelope = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc: raise ValueError("unable to read valid model artifact JSON") from exc
    if not isinstance(envelope, dict) or set(envelope) != {"payload", "artifact_sha256"}:
        raise ValueError("model artifact envelope is incomplete")
    payload = envelope["payload"]
    if not isinstance(payload, dict) or payload.get("artifact_schema") != ARTIFACT_SCHEMA:
        raise ValueError("unsupported model artifact schema")
    if hashlib.sha256(_canonical_bytes(payload)).hexdigest() != envelope["artifact_sha256"]:
        raise ValueError("model artifact integrity verification failed")
    if payload.get("lifecycle_status") != "research_only" or payload.get("promotion_eligible") is not False or payload.get("deployment_authorized") is not False:
        raise ValueError("research artifact has unsafe lifecycle flags")
    provenance, model = payload.get("training_provenance"), payload.get("model")
    if not isinstance(provenance, dict) or not isinstance(model, dict):
        raise ValueError("model artifact is missing provenance or parameters")
    required_provenance = (
        "dataset_sha256", "dataset_schema_version", "fit_cutoff_utc",
        "model_family", "code_version",
    )
    if any(
        not isinstance(provenance.get(key), str) or not provenance[key].strip()
        for key in required_provenance
    ):
        raise ValueError("model artifact has incomplete dataset or code provenance")
    if not re.fullmatch(r"[0-9a-f]{64}", provenance["dataset_sha256"]):
        raise ValueError("model artifact dataset digest must be a lowercase SHA-256")
    if provenance["code_version"] == "unversioned":
        raise ValueError("model artifact lacks a concrete code version")
    try:
        dataset_created = datetime.fromisoformat(
            provenance["dataset_created_at_utc"].replace("Z", "+00:00")
        )
    except (KeyError, AttributeError, TypeError, ValueError) as exc:
        raise ValueError("model artifact has an invalid dataset creation timestamp") from exc
    if dataset_created.tzinfo is None or dataset_created.utcoffset() is None:
        raise ValueError("dataset creation timestamp must include a timezone")
    source_ids = provenance.get("source_ids")
    if (
        not isinstance(source_ids, list)
        or not source_ids
        or any(not isinstance(source, str) or not source.strip() for source in source_ids)
        or len(source_ids) != len(set(source_ids))
    ):
        raise ValueError("model artifact has invalid or duplicate source identifiers")
    approval_pairs = provenance.get("source_approval_references")
    if not isinstance(approval_pairs, list):
        raise ValueError("model artifact has invalid source approval provenance")
    approvals = {}
    for pair in approval_pairs:
        if (
            not isinstance(pair, list)
            or len(pair) != 2
            or not isinstance(pair[0], str)
            or not pair[0].strip()
            or not isinstance(pair[1], str)
            or not pair[1].strip()
            or pair[0] in approvals
        ):
            raise ValueError("model artifact has invalid source approval provenance")
        approvals[pair[0]] = pair[1]
    if set(approvals) != set(source_ids):
        raise ValueError("model artifact source approvals do not match source identifiers")
    reconciliation_source = provenance.get("reconciliation_reference_source")
    reconciliation_sources = provenance.get("reconciliation_sources")
    if (
        not isinstance(reconciliation_source, str)
        or not reconciliation_source.strip()
        or not isinstance(reconciliation_sources, list)
        or not reconciliation_sources
        or any(not isinstance(source, str) or not source.strip() for source in reconciliation_sources)
        or len(reconciliation_sources) != len(set(reconciliation_sources))
        or reconciliation_source not in reconciliation_sources
        or not set(source_ids).issubset(reconciliation_sources)
    ):
        raise ValueError("model artifact has invalid reconciliation provenance")
    try:
        fit_cutoff = datetime.fromisoformat(provenance["fit_cutoff_utc"].replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("model artifact fit cutoff must be a valid ISO-8601 timestamp") from exc
    if fit_cutoff.tzinfo is None or fit_cutoff.utcoffset() is None:
        raise ValueError("model artifact fit cutoff must include a timezone")
    count = provenance.get("dataset_record_count")
    if isinstance(count, bool) or not isinstance(count, int) or count <= 0:
        raise ValueError("model artifact has an invalid dataset record count")
    if provenance.get("model_family") != model.get("family"):
        raise ValueError("model family does not match training provenance")
    if model.get("family") not in {"expected_goals", "poisson_decay", "dixon_coles_decay"}:
        raise ValueError("model artifact contains an unsupported model family")
    if not isinstance(model.get("parameters"), dict) or not model["parameters"]:
        raise ValueError("model artifact contains missing or invalid model parameters")
    parameters = model["parameters"]
    try:
        model_cutoff_raw = parameters["fit_cutoff_utc"]
        model_cutoff = datetime.fromisoformat(model_cutoff_raw.replace("Z", "+00:00"))
    except (KeyError, AttributeError, TypeError, ValueError) as exc:
        raise ValueError("model parameters are missing a valid fit cutoff") from exc
    if model_cutoff.tzinfo is None or model_cutoff.utcoffset() is None:
        raise ValueError("model parameter fit cutoff must include a timezone")
    if model_cutoff.astimezone().timestamp() != fit_cutoff.astimezone().timestamp():
        raise ValueError("model fit cutoff does not match training provenance")
    training_rows = parameters.get("training_rows")
    if isinstance(training_rows, bool) or not isinstance(training_rows, int) or training_rows <= 0:
        raise ValueError("model artifact has an invalid training row count")
    if training_rows > count:
        raise ValueError("model training row count exceeds verified dataset record count")
    return payload

"""Generate real Over 2.5 research reports from supplied, timestamped source data.

No fixtures or historical results are bundled. Inputs must be operator-supplied
canonical match history, scheduled fixture records and a source-rights manifest.
The fitted model is explicitly research-only and is not a validated predictor.
"""
from __future__ import annotations

import argparse
import csv
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import tempfile
from typing import Any
from zoneinfo import ZoneInfo

from omegaplus_engine.data.ingest import load_matches_csv
from omegaplus_engine.reporting.daily_publication import publish_daily_report
from omegaplus_engine.reporting.performance_ledger import PredictionPerformanceLedger
from omegaplus_engine.strategy.runner import fit_decayed_goal_rate_model

_WAT = ZoneInfo("Africa/Lagos")
_FIXTURE_COLUMNS = {
    "fixture_id", "kickoff_utc", "competition", "home_team", "away_team",
    "source", "retrieved_at_utc", "status",
}
_ALLOWED_FIXTURE_STATES = {"scheduled", "not_started", "upcoming"}
_EXCLUDED_FIXTURE_STATES = {"live", "in_progress", "finished", "full_time", "completed", "postponed", "cancelled", "abandoned", "suspended"}


def _timestamp(value: Any, field: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a non-empty ISO-8601 timestamp")
    try:
        result = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"{field} must be a valid ISO-8601 timestamp") from exc
    if result.tzinfo is None or result.utcoffset() is None:
        raise ValueError(f"{field} must include a timezone")
    return result.astimezone(timezone.utc)


def _required(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a non-empty string")
    return value.strip()


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _reject_secret_fields(value: Any, path: str = "manifest") -> None:
    """Prevent credentials from being copied into public report provenance."""
    forbidden = {"api_key", "apikey", "access_token", "refresh_token", "token",
                 "password", "client_secret", "secret", "authorization", "cookie"}
    if isinstance(value, dict):
        for key, child in value.items():
            normalized = str(key).casefold().replace("-", "_")
            if normalized in forbidden:
                raise ValueError(f"{path} contains a credential-like field: {key}")
            _reject_secret_fields(child, f"{path}.{key}")
    elif isinstance(value, list):
        for index, child in enumerate(value):
            _reject_secret_fields(child, f"{path}[{index}]")


def _load_rights_manifest(path: Path) -> dict:
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError("unable to read source-rights manifest JSON") from exc
    if not isinstance(manifest, dict) or not manifest:
        raise ValueError("source-rights manifest must be a non-empty JSON object")
    _reject_secret_fields(manifest)
    source_ids = manifest.get("history_source_ids")
    if (not isinstance(source_ids, list) or not source_ids
            or any(not isinstance(item, str) or not item.strip() for item in source_ids)
            or any(item != item.strip() for item in source_ids)
            or len(set(source_ids)) != len(source_ids)):
        raise ValueError("history_source_ids must be a unique non-empty list")
    _required(manifest.get("fixture_source_id"), "fixture_source_id")
    _required(manifest.get("history_rights_review_reference"), "history_rights_review_reference")
    _required(manifest.get("fixture_rights_review_reference"), "fixture_rights_review_reference")
    return manifest


def _load_fixtures(path: Path, *, source_id: str, forecast_at: datetime) -> tuple[list[dict], int]:
    fixtures = []
    seen_ids: set[str] = set()
    seen_identity: set[tuple] = set()
    excluded = 0
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames is None:
            raise ValueError("fixture CSV is empty or has no header")
        missing = sorted(_FIXTURE_COLUMNS - set(reader.fieldnames))
        if missing:
            raise ValueError(f"fixture CSV missing columns: {', '.join(missing)}")
        for line, row in enumerate(reader, start=2):
            fixture_id = _required(row.get("fixture_id"), f"line {line}: fixture_id")
            source = _required(row.get("source"), f"line {line}: source")
            if source != source_id:
                raise ValueError(f"line {line}: fixture source does not match rights manifest")
            status = _required(row.get("status"), f"line {line}: status").casefold()
            if status in _EXCLUDED_FIXTURE_STATES:
                excluded += 1
                continue
            if status not in _ALLOWED_FIXTURE_STATES:
                raise ValueError(f"line {line}: unsupported fixture status {status!r}")
            if fixture_id in seen_ids:
                raise ValueError(f"line {line}: duplicate fixture_id {fixture_id!r}")
            seen_ids.add(fixture_id)
            kickoff = _timestamp(row.get("kickoff_utc"), f"line {line}: kickoff_utc")
            retrieved = _timestamp(row.get("retrieved_at_utc"), f"line {line}: retrieved_at_utc")
            if retrieved > forecast_at:
                raise ValueError(f"line {line}: fixture snapshot was retrieved after forecast time")
            if kickoff <= forecast_at:
                excluded += 1
                continue
            competition = _required(row.get("competition"), f"line {line}: competition")
            home = _required(row.get("home_team"), f"line {line}: home_team")
            away = _required(row.get("away_team"), f"line {line}: away_team")
            if home.casefold() == away.casefold():
                raise ValueError(f"line {line}: home and away teams must be distinct")
            identity = (kickoff, competition.casefold(), home.casefold(), away.casefold())
            if identity in seen_identity:
                raise ValueError(f"line {line}: duplicate fixture identity")
            seen_identity.add(identity)
            fixtures.append({
                "fixture_id": fixture_id,
                "match_id": fixture_id,
                "kickoff_utc": kickoff,
                "competition": competition,
                "home_team": home,
                "away_team": away,
                "source": source,
                "retrieved_at_utc": retrieved,
            })
    if not fixtures:
        raise ValueError("fixture input contains no eligible future scheduled fixtures")
    return fixtures, excluded


def _atomic_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", newline="\n", dir=path.parent,
            prefix=f".{path.name}.", suffix=".tmp", delete=False,
        ) as handle:
            temporary = Path(handle.name)
            json.dump(payload, handle, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
        temporary = None
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def generate_and_publish_daily_report(
    *,
    history_csv: str | Path,
    fixtures_csv: str | Path,
    source_manifest_json: str | Path,
    report_id: str,
    minimum_training_rows: int,
    json_output: str | Path,
    markdown_output: str | Path,
    ledger_path: str | Path,
    forecast_at_utc: datetime | None = None,
    half_life_days: float = 90.0,
    prior_strength: float = 8.0,
    dixon_coles_rho: float = 0.0,
) -> dict:
    """Fit a point-in-time research model, generate actual fixture forecasts and publish."""
    report_id = _required(report_id, "report_id")
    if isinstance(minimum_training_rows, bool) or not isinstance(minimum_training_rows, int) or minimum_training_rows < 1:
        raise ValueError("minimum_training_rows must be a positive integer")
    forecast_at = forecast_at_utc or datetime.now(timezone.utc)
    if forecast_at.tzinfo is None or forecast_at.utcoffset() is None:
        raise ValueError("forecast_at_utc must be timezone-aware")
    forecast_at = forecast_at.astimezone(timezone.utc)

    history_path, fixture_path, rights_path = map(Path, (history_csv, fixtures_csv, source_manifest_json))
    json_path, markdown_path = Path(json_output), Path(markdown_output)
    output_paths = {json_path.resolve(), markdown_path.resolve()}
    input_paths = {history_path.resolve(), fixture_path.resolve(), rights_path.resolve()}
    if len(output_paths) != 2:
        raise ValueError("JSON and Markdown outputs must use different file paths")
    if output_paths & input_paths:
        raise ValueError("report outputs must not overwrite any source input file")
    if str(ledger_path) != ":memory:" and Path(ledger_path).resolve() in output_paths:
        raise ValueError("report outputs must not overwrite the SQLite ledger")
    for path, field in ((history_path, "history_csv"), (fixture_path, "fixtures_csv"), (rights_path, "source_manifest_json")):
        if not path.is_file():
            raise ValueError(f"{field} does not exist: {path}")

    rights = _load_rights_manifest(rights_path)
    history = load_matches_csv(history_path)
    history_source_ids = set(rights["history_source_ids"])
    actual_history_sources = {record.source for record in history}
    if not actual_history_sources.issubset(history_source_ids):
        raise ValueError("historical CSV contains source IDs not covered by the source-rights manifest")

    fixtures, excluded_fixtures = _load_fixtures(
        fixture_path, source_id=rights["fixture_source_id"], forecast_at=forecast_at
    )
    model = fit_decayed_goal_rate_model(
        history, fit_cutoff_utc=forecast_at, half_life_days=half_life_days,
        prior_strength=prior_strength, rho=dixon_coles_rho,
    )
    if model.training_rows < minimum_training_rows:
        raise ValueError(
            f"only {model.training_rows} point-in-time historical rows are eligible; "
            f"minimum_training_rows={minimum_training_rows}"
        )

    history_sha = _sha256(history_path)
    fixture_sha = _sha256(fixture_path)
    rights_sha = _sha256(rights_path)
    model_config = {
        "family": "time_decayed_venue_split_dixon_coles" if dixon_coles_rho else "time_decayed_venue_split_poisson",
        "half_life_days": float(half_life_days),
        "prior_strength": float(prior_strength),
        "dixon_coles_rho": float(dixon_coles_rho),
        "training_rows": model.training_rows,
        "fit_cutoff_utc": forecast_at.isoformat().replace("+00:00", "Z"),
    }
    run_material = json.dumps({
        "history_sha256": history_sha, "fixtures_sha256": fixture_sha,
        "rights_manifest_sha256": rights_sha, "model_config": model_config,
    }, sort_keys=True, separators=(",", ":"), allow_nan=False)
    model_run_id = "sha256:" + hashlib.sha256(run_material.encode("utf-8")).hexdigest()

    selections = []
    for fixture in fixtures:
        competition_key = fixture["competition"].strip().casefold()
        home_key = fixture["home_team"].strip().casefold()
        away_key = fixture["away_team"].strip().casefold()
        if competition_key not in model.competition_rates:
            raise ValueError(
                f"no historical competition prior for {fixture['competition']}; "
                "fixture was not forecast"
            )
        if (competition_key, home_key) not in model.home_stats:
            raise ValueError(f"no historical home-venue record for {fixture['home_team']}")
        if (competition_key, away_key) not in model.away_stats:
            raise ValueError(f"no historical away-venue record for {fixture['away_team']}")
        prediction = model.predict(
            home_team=fixture["home_team"], away_team=fixture["away_team"],
            competition=fixture["competition"],
        )
        probability = prediction["over_2_5_probability"]
        if isinstance(probability, bool) or not isinstance(probability, (int, float)) or not math.isfinite(probability) or not 0 <= probability <= 1:
            raise ArithmeticError("model returned an invalid Over 2.5 probability")
        stable = f"{report_id}|{fixture['fixture_id']}|over_2_5"
        selection_id = "sel-" + hashlib.sha256(stable.encode("utf-8")).hexdigest()[:24]
        selections.append({
            "selection_id": selection_id,
            "match_id": fixture["match_id"],
            "competition": fixture["competition"],
            "home_team": fixture["home_team"],
            "away_team": fixture["away_team"],
            "kickoff_utc": fixture["kickoff_utc"].isoformat().replace("+00:00", "Z"),
            "market": "over_2_5",
            "selection": "Over 2.5 goals",
            "confidence_pct": round(probability * 100, 4),
            "source_refs": [
                f"fixture-source:{fixture['source']}:{fixture['fixture_id']}",
                f"history-snapshot:sha256:{history_sha}",
                f"model-run:{model_run_id}",
            ],
            "model_probability": probability,
            "expected_goals": {
                "home": prediction["home_expected_goals"],
                "away": prediction["away_expected_goals"],
            },
        })

    source_manifest = {
        "history_source_ids": sorted(actual_history_sources),
        "fixture_source_id": rights["fixture_source_id"],
        "history_rights_review_reference": rights["history_rights_review_reference"],
        "fixture_rights_review_reference": rights["fixture_rights_review_reference"],
        "operator_source_rights_manifest": rights,
        "input_fingerprints": {
            "history_csv_sha256": history_sha,
            "fixtures_csv_sha256": fixture_sha,
            "source_rights_manifest_sha256": rights_sha,
        },
        "model_run_id": model_run_id,
        "model_config": model_config,
        "eligible_historical_rows": model.training_rows,
        "eligible_fixture_count": len(fixtures),
        "excluded_fixture_count": excluded_fixtures,
        "forecast_at_utc": forecast_at.isoformat().replace("+00:00", "Z"),
        "model_validation_status": "not_established",
        "probability_calibration_status": "not_established",
        "research_forecast_generation": "enabled",
        "research_forecast_publication": "enabled",
        "forecast_authorization": "research_only_enabled",
        "production_forecasting": False,
        "production_authorization": "not_granted",
        "model_promotion": False,
    }
    report = {
        "report_id": report_id,
        "report_date_wat": forecast_at.astimezone(_WAT).date().isoformat(),
        "report_type": "OMEGAPLUS OVER 2.5 RESEARCH FORECAST",
        "published_at_utc": forecast_at.isoformat().replace("+00:00", "Z"),
        "source_manifest": source_manifest,
        "selections": selections,
    }

    if ledger_path != ":memory:":
        Path(ledger_path).parent.mkdir(parents=True, exist_ok=True)
    ledger = PredictionPerformanceLedger(ledger_path)
    publication = publish_daily_report(report, destination=markdown_path, ledger=ledger)
    # The immutable ledger check must succeed before any existing report artifact changes.
    _atomic_json(json_path, report)
    return {
        "report_id": report_id,
        "model_run_id": model_run_id,
        "training_rows": model.training_rows,
        "eligible_fixtures": len(fixtures),
        "excluded_fixtures": excluded_fixtures,
        "json_report": str(json_path),
        "markdown_report": str(markdown_path),
        "publication": publication,
        "forecast_status": "research_only_enabled_not_validated",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="omegaplus-run-daily-report",
        description="Generate and publish real Over 2.5 research forecasts from supplied source data.",
    )
    parser.add_argument("--history", required=True, help="Canonical historical results CSV")
    parser.add_argument("--fixtures", required=True, help="Upcoming fixture CSV with explicit status and retrieval timestamp")
    parser.add_argument("--source-manifest", required=True, help="Operator-reviewed source-rights JSON")
    parser.add_argument("--report-id", required=True, help="Unique immutable report identifier")
    parser.add_argument("--forecast-at-utc", required=True, help="Fixed timezone-aware ISO-8601 forecast timestamp; retain it for idempotent retries")
    parser.add_argument("--minimum-training-rows", required=True, type=int, help="Operator-selected minimum point-in-time training rows")
    parser.add_argument("--json-output", required=True, help="Generated JSON report path")
    parser.add_argument("--markdown-output", required=True, help="Published Markdown report path")
    parser.add_argument("--ledger", required=True, help="Persistent SQLite performance ledger")
    parser.add_argument("--half-life-days", type=float, default=90.0)
    parser.add_argument("--prior-strength", type=float, default=8.0)
    parser.add_argument("--dixon-coles-rho", type=float, default=0.0)
    args = parser.parse_args(argv)
    try:
        result = generate_and_publish_daily_report(
            history_csv=args.history, fixtures_csv=args.fixtures,
            source_manifest_json=args.source_manifest, report_id=args.report_id,
            minimum_training_rows=args.minimum_training_rows,
            forecast_at_utc=_timestamp(args.forecast_at_utc, "forecast_at_utc"),
            json_output=args.json_output, markdown_output=args.markdown_output,
            ledger_path=args.ledger, half_life_days=args.half_life_days,
            prior_strength=args.prior_strength, dixon_coles_rho=args.dixon_coles_rho,
        )
    except (OSError, ValueError, TypeError, KeyError, ArithmeticError) as exc:
        parser.exit(2, f"Daily forecast generation failed: {exc}\n")
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

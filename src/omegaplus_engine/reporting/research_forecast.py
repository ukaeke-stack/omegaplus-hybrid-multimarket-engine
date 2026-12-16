"""Research-only Over 2.5 forecast report orchestration.

This module connects the existing time-decayed strategy runner to the daily
append-only publisher. Probabilities are raw and uncalibrated; no production
authorization or model promotion is implied.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from hashlib import sha256
import json
from typing import Iterable, Mapping
from zoneinfo import ZoneInfo

from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.strategy.contracts import StrategyCandidate
from omegaplus_engine.strategy.runner import run_strategy_candidate

WAT = ZoneInfo("Africa/Lagos")


@dataclass(frozen=True, slots=True)
class ResearchFixture:
    """Upcoming fixture plus explicit source references from reviewed capture."""

    match_id: str
    competition: str
    home_team: str
    away_team: str
    kickoff_utc: datetime
    source_refs: tuple[str, ...]

    def __post_init__(self) -> None:
        for field_name in ("match_id", "competition", "home_team", "away_team"):
            value = getattr(self, field_name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{field_name} must be a non-empty string")
        if self.home_team.strip().casefold() == self.away_team.strip().casefold():
            raise ValueError("home_team and away_team must be distinct")
        if not isinstance(self.kickoff_utc, datetime) or self.kickoff_utc.tzinfo is None or self.kickoff_utc.utcoffset() is None:
            raise ValueError("kickoff_utc must be timezone-aware")
        if not isinstance(self.source_refs, (tuple, list)) or not self.source_refs:
            raise ValueError("each fixture must include at least one source reference")
        if any(not isinstance(ref, str) or not ref.strip() for ref in self.source_refs):
            raise ValueError("fixture source references must be non-empty strings")
        if len(set(self.source_refs)) != len(self.source_refs):
            raise ValueError("fixture source references must be unique")
        object.__setattr__(self, "source_refs", tuple(self.source_refs))


def _aware_utc(value: datetime, field: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    return value.astimezone(timezone.utc)


def _dataset_fingerprint(history: tuple[MatchRecord, ...], cutoff: datetime) -> str:
    eligible = [
        row for row in history
        if _aware_utc(row.kickoff_utc, "history kickoff_utc") < cutoff
        and _aware_utc(row.retrieved_at_utc, "history retrieved_at_utc") < cutoff
    ]
    payload = [
        {
            "match_id": row.match_id,
            "kickoff_utc": _aware_utc(row.kickoff_utc, "kickoff_utc").isoformat(),
            "competition": row.competition,
            "home_team": row.home_team,
            "away_team": row.away_team,
            "home_goals": row.home_goals,
            "away_goals": row.away_goals,
            "source": row.source,
            "retrieved_at_utc": _aware_utc(row.retrieved_at_utc, "retrieved_at_utc").isoformat(),
        }
        for row in sorted(eligible, key=lambda item: (item.kickoff_utc, item.match_id))
    ]
    if not payload:
        raise ValueError("no historical records were available before fit_cutoff_utc")
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return "sha256:" + sha256(canonical.encode("utf-8")).hexdigest()


def generate_and_publish_research_over25_report(
    history: Iterable[MatchRecord],
    fixtures: Iterable[ResearchFixture],
    candidate: StrategyCandidate,
    *,
    fit_cutoff_utc: datetime,
    generated_at_utc: datetime,
    source_manifest: Mapping,
    publisher: object,
) -> dict:
    """Generate raw Over 2.5 probabilities and append one immutable WAT-dated report.

    A source manifest must explicitly state that its rights review is approved,
    that research forecasting is a permitted use, and when the review occurred.
    Every fixture must carry at least one independently traceable source ref.
    """
    if not isinstance(candidate, StrategyCandidate) or candidate.market_id != "over_2_5":
        raise ValueError("candidate must be a StrategyCandidate for over_2_5")
    if candidate.strategy_family not in {"poisson_decay", "dixon_coles_decay"}:
        raise ValueError("candidate strategy family is not executable by the research runner")
    if not callable(getattr(publisher, "publish", None)):
        raise ValueError("publisher must provide a callable publish method")

    cutoff = _aware_utc(fit_cutoff_utc, "fit_cutoff_utc")
    generated = _aware_utc(generated_at_utc, "generated_at_utc")
    if cutoff >= generated:
        raise ValueError("fit_cutoff_utc must be earlier than generated_at_utc")

    if not isinstance(source_manifest, Mapping):
        raise ValueError("source_manifest must be a mapping")
    if source_manifest.get("rights_review_status") != "approved":
        raise ValueError("source manifest must have rights_review_status='approved'")
    permitted = source_manifest.get("permitted_use")
    if isinstance(permitted, str):
        permitted_values = {permitted}
    elif isinstance(permitted, (list, tuple, set)) and all(isinstance(item, str) for item in permitted):
        permitted_values = set(permitted)
    else:
        raise ValueError("source manifest permitted_use must be a string or list of strings")
    if "research_forecasting" not in permitted_values:
        raise ValueError("source manifest must permit research_forecasting")
    reviewed_at = source_manifest.get("reviewed_at_utc")
    if not isinstance(reviewed_at, str):
        raise ValueError("source manifest must include reviewed_at_utc")
    try:
        reviewed = datetime.fromisoformat(reviewed_at.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("source manifest reviewed_at_utc must be ISO-8601") from exc
    reviewed = _aware_utc(reviewed, "source manifest reviewed_at_utc")
    if reviewed > generated:
        raise ValueError("source rights review cannot be later than report generation")

    rows = tuple(history)
    fixture_rows = tuple(fixtures)
    if not rows:
        raise ValueError("historical match data is empty")
    if not fixture_rows:
        raise ValueError("no upcoming fixtures were supplied")
    if any(not isinstance(row, MatchRecord) for row in rows):
        raise ValueError("history must contain MatchRecord values")
    for index, row in enumerate(rows):
        if not isinstance(row.result_state, str) or row.result_state.strip().lower() not in {"final", "finished", "full_time"}:
            raise ValueError(f"history[{index}] must explicitly declare a final result state")
    if any(not isinstance(row, ResearchFixture) for row in fixture_rows):
        raise ValueError("fixtures must contain ResearchFixture values")

    match_ids = [row.match_id for row in fixture_rows]
    if len(match_ids) != len(set(match_ids)):
        raise ValueError("fixture list contains duplicate match_id values")
    if any(_aware_utc(row.kickoff_utc, "fixture kickoff_utc") <= generated for row in fixture_rows):
        raise ValueError("every forecast must be generated before its fixture kickoff")

    historical_sources = {row.source for row in rows if row.kickoff_utc < cutoff and row.retrieved_at_utc < cutoff}
    declared_sources = source_manifest.get("sources")
    if (not isinstance(declared_sources, (list, tuple)) or not declared_sources
            or any(not isinstance(item, str) or not item.strip() for item in declared_sources)):
        raise ValueError("source manifest must list non-empty reviewed historical source identifiers")
    if not historical_sources.issubset(set(declared_sources)):
        raise ValueError("source manifest does not cover every eligible historical source")

    dataset_fingerprint = _dataset_fingerprint(rows, cutoff)
    selections = []
    for fixture in sorted(fixture_rows, key=lambda item: (item.kickoff_utc, item.match_id)):
        result = run_strategy_candidate(
            candidate,
            rows,
            fit_cutoff_utc=cutoff,
            home_team=fixture.home_team,
            away_team=fixture.away_team,
            competition=fixture.competition,
        )
        probability = result["prediction"]["over_2_5_probability"]
        if not 0.0 <= probability <= 1.0:
            raise ArithmeticError("model returned an invalid Over 2.5 probability")
        selections.append({
            "match_id": fixture.match_id,
            "competition": fixture.competition,
            "home_team": fixture.home_team,
            "away_team": fixture.away_team,
            "kickoff_utc": _aware_utc(fixture.kickoff_utc, "fixture kickoff_utc"),
            "market": "over_2_5",
            "selection": "Over 2.5 goals",
            "confidence_pct": round(probability * 100.0, 4),
            "source_refs": list(fixture.source_refs),
        })

    manifest = dict(source_manifest)
    manifest.update({
        "historical_dataset_fingerprint": dataset_fingerprint,
        "candidate_id": candidate.candidate_id,
        "candidate_artifact_fingerprint": candidate.artifact_fingerprint,
        "candidate_code_version": candidate.code_version,
        "fit_cutoff_utc": cutoff.isoformat().replace("+00:00", "Z"),
        "probability_interpretation": "raw_uncalibrated_model_probability",
        "calibration_status": "not_calibrated",
        "authorization": "research_only",
    })
    report_date_wat = generated.astimezone(WAT).date().isoformat()
    published = publisher.publish(
        report_date_wat=report_date_wat,
        report_type="omegaplus_over25",
        published_at_utc=generated,
        selections=selections,
        source_manifest=manifest,
    )
    return {
        **published,
        "report_date_wat": report_date_wat,
        "selection_count": len(selections),
        "dataset_fingerprint": dataset_fingerprint,
        "candidate_id": candidate.candidate_id,
        "probability_interpretation": "raw_uncalibrated_model_probability",
        "status": "research_report_published_not_validated",
        "production_eligible": False,
        "deployment_authorized": False,
    }

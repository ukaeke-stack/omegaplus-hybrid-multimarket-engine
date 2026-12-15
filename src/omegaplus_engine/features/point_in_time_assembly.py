"""Per-target historical features constrained by the target kickoff and eligibility manifest."""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
import hashlib
import json
import re
from statistics import mean

from omegaplus_engine.data.schema_v2 import CanonicalMatchV2


def _utc(value: datetime, field: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    return value.astimezone(timezone.utc)


def _iso(value: datetime) -> str:
    return _utc(value, "timestamp").isoformat().replace("+00:00", "Z")


def _team_summary(rows: Sequence[tuple[CanonicalMatchV2, bool]]) -> dict[str, object]:
    goals_for: list[float] = []
    goals_against: list[float] = []
    points: list[float] = []
    clean_sheets = 0
    overs = 0
    for match, is_home in rows:
        scored = match.home_goals if is_home else match.away_goals
        conceded = match.away_goals if is_home else match.home_goals
        goals_for.append(float(scored))
        goals_against.append(float(conceded))
        points.append(3.0 if scored > conceded else 1.0 if scored == conceded else 0.0)
        clean_sheets += int(conceded == 0)
        overs += int(match.home_goals + match.away_goals >= 3)
    count = len(rows)
    return {
        "matches": count,
        "goals_for_avg": round(mean(goals_for), 4) if count else None,
        "goals_against_avg": round(mean(goals_against), 4) if count else None,
        "points_per_match": round(mean(points), 4) if count else None,
        "clean_sheet_rate": round(clean_sheets / count, 4) if count else None,
        "over_2_5_rate": round(overs / count, 4) if count else None,
    }


def build_point_in_time_feature_assembly(
    records: Sequence[CanonicalMatchV2],
    *,
    eligibility_manifest: Mapping[str, object],
    target_match_ids: Sequence[str],
    team_window: int = 5,
    competition_window: int = 50,
) -> dict[str, object]:
    """Build one independently-cut feature row per target match.

    Source matches must be eligible in the supplied manifest, have kickoff
    strictly before the target kickoff, and have independently evidenced
    availability strictly before that same kickoff. Target outcomes are never
    read into a feature value. This is feature assembly only, not label
    generation, model training, or a forecast.
    """
    if not isinstance(records, Sequence) or isinstance(records, (str, bytes)):
        raise ValueError("records must be a sequence of CanonicalMatchV2 rows")
    rows = list(records)
    if any(not isinstance(row, CanonicalMatchV2) for row in rows):
        raise ValueError("records must contain only CanonicalMatchV2 rows")
    record_by_id = {row.match_id: row for row in rows}
    if len(record_by_id) != len(rows):
        raise ValueError("records contain duplicate match_id values")
    if not isinstance(target_match_ids, Sequence) or isinstance(target_match_ids, (str, bytes)) or not target_match_ids:
        raise ValueError("target_match_ids must be a non-empty sequence")
    if any(not isinstance(mid, str) or not mid.strip() for mid in target_match_ids):
        raise ValueError("target_match_ids must contain non-empty strings")
    if len(set(target_match_ids)) != len(target_match_ids):
        raise ValueError("target_match_ids must be unique")
    for name, value in (("team_window", team_window), ("competition_window", competition_window)):
        if not isinstance(value, int) or isinstance(value, bool) or value < 1:
            raise ValueError(f"{name} must be an integer of at least 1")

    if not isinstance(eligibility_manifest, Mapping):
        raise ValueError("eligibility_manifest must be a mapping")
    if eligibility_manifest.get("manifest_schema") != "omegaplus-historical-eligibility-v1":
        raise ValueError("unsupported historical eligibility manifest schema")
    parent_fingerprint = eligibility_manifest.get("dataset_fingerprint")
    if not isinstance(parent_fingerprint, str) or re.fullmatch(r"[0-9a-f]{64}", parent_fingerprint) is None:
        raise ValueError("eligibility manifest has an invalid dataset fingerprint")
    raw_entries = eligibility_manifest.get("entries")
    if not isinstance(raw_entries, list):
        raise ValueError("eligibility manifest entries must be a list")

    entry_by_id: dict[str, Mapping[str, object]] = {}
    for entry in raw_entries:
        if not isinstance(entry, Mapping):
            raise ValueError("eligibility manifest entries must be mappings")
        mid = entry.get("match_id")
        if not isinstance(mid, str) or not mid or mid in entry_by_id:
            raise ValueError("eligibility manifest contains an invalid or duplicate match_id")
        entry_by_id[mid] = entry
    if set(entry_by_id) != set(record_by_id):
        raise ValueError("eligibility manifest must cover exactly the supplied records")

    available_by_id: dict[str, datetime] = {}
    for mid, entry in entry_by_id.items():
        eligible = entry.get("eligible_for_point_in_time_feature_history")
        reasons = entry.get("exclusion_reasons")
        if not isinstance(eligible, bool) or not isinstance(reasons, list) or any(not isinstance(x, str) for x in reasons):
            raise ValueError(f"eligibility entry for {mid} has an invalid decision or exclusion reasons")
        available_text = entry.get("available_at_utc")
        evidence = entry.get("availability_evidence_ref")
        if eligible:
            if not isinstance(available_text, str) or not available_text.strip():
                raise ValueError(f"eligible entry for {mid} lacks available_at_utc")
            if not isinstance(evidence, str) or not evidence.strip():
                raise ValueError(f"eligible entry for {mid} lacks availability evidence")
            try:
                available = datetime.fromisoformat(available_text.replace("Z", "+00:00"))
            except ValueError as exc:
                raise ValueError(f"eligible entry for {mid} has invalid available_at_utc") from exc
            available_by_id[mid] = _utc(available, f"available_at_utc[{mid}]")

    for target_id in target_match_ids:
        if target_id not in record_by_id:
            raise ValueError(f"unknown target match_id: {target_id}")
        target = record_by_id[target_id]
        target_entry = entry_by_id[target_id]
        if target_entry["eligible_for_point_in_time_feature_history"] is not True:
            raise ValueError(f"target match {target_id} is not eligible: {target_entry['exclusion_reasons']}")
        if target.date_precision != "timestamp" or target.kickoff_utc is None:
            raise ValueError(f"target match {target_id} lacks timestamp-precision kickoff")
        home_id, away_id = target_entry.get("home_team_id"), target_entry.get("away_team_id")
        if not isinstance(home_id, str) or not home_id or not isinstance(away_id, str) or not away_id or home_id == away_id:
            raise ValueError(f"target match {target_id} has unresolved team identities")

    assembled: list[dict[str, object]] = []
    for target_id in target_match_ids:
        target = record_by_id[target_id]
        target_entry = entry_by_id[target_id]
        cutoff = _utc(target.kickoff_utc, f"target kickoff[{target_id}]")
        home_id = str(target_entry["home_team_id"])
        away_id = str(target_entry["away_team_id"])

        history: list[CanonicalMatchV2] = []
        for candidate in rows:
            if candidate.match_id == target_id:
                continue
            entry = entry_by_id[candidate.match_id]
            if entry["eligible_for_point_in_time_feature_history"] is not True:
                continue
            if candidate.date_precision != "timestamp" or candidate.kickoff_utc is None:
                continue
            if _utc(candidate.kickoff_utc, f"kickoff[{candidate.match_id}]") >= cutoff:
                continue
            if available_by_id[candidate.match_id] >= cutoff:
                continue
            history.append(candidate)
        history.sort(key=lambda item: (_utc(item.kickoff_utc, "kickoff_utc"), item.match_id))

        def identity_for(candidate: CanonicalMatchV2, side: str) -> object:
            return entry_by_id[candidate.match_id].get(f"{side}_team_id")

        def team_sample(team_id: str, venue: str | None = None) -> list[tuple[CanonicalMatchV2, bool]]:
            selected: list[tuple[CanonicalMatchV2, bool]] = []
            for candidate in history:
                is_home = identity_for(candidate, "home") == team_id
                is_away = identity_for(candidate, "away") == team_id
                if not (is_home or is_away):
                    continue
                if venue == "home" and not is_home:
                    continue
                if venue == "away" and not is_away:
                    continue
                selected.append((candidate, is_home))
            return selected[-team_window:]

        def h2h_sample() -> list[tuple[CanonicalMatchV2, bool]]:
            selected = [
                (candidate, identity_for(candidate, "home") == home_id)
                for candidate in history
                if {identity_for(candidate, "home"), identity_for(candidate, "away")} == {home_id, away_id}
            ]
            return selected[-team_window:]

        competition_rows = [
            candidate for candidate in history if candidate.competition_id == target.competition_id
        ][-competition_window:]

        def provenance(sample: Sequence[CanonicalMatchV2]) -> list[dict[str, str]]:
            return [{
                "match_id": item.match_id,
                "available_at_utc": _iso(available_by_id[item.match_id]),
                "availability_evidence_ref": str(entry_by_id[item.match_id]["availability_evidence_ref"]),
                "source_id": item.upstream_source,
                "source_url": item.upstream_source_url,
                "licence_reference": item.upstream_licence,
            } for item in sample]

        home_overall = team_sample(home_id)
        home_at_home = team_sample(home_id, "home")
        away_overall = team_sample(away_id)
        away_away = team_sample(away_id, "away")
        h2h = h2h_sample()
        comp_totals = [float(item.home_goals + item.away_goals) for item in competition_rows]
        features = {
            "home_team_overall": _team_summary(home_overall),
            "home_team_at_home": _team_summary(home_at_home),
            "away_team_overall": _team_summary(away_overall),
            "away_team_away": _team_summary(away_away),
            "head_to_head_home_perspective": _team_summary(h2h),
            "competition": {
                "matches": len(competition_rows),
                "goals_per_match": round(mean(comp_totals), 4) if comp_totals else None,
                "over_2_5_rate": round(sum(total >= 3 for total in comp_totals) / len(comp_totals), 4) if comp_totals else None,
            },
        }
        sample_map = {
            "home_team_overall": [item for item, _ in home_overall],
            "home_team_at_home": [item for item, _ in home_at_home],
            "away_team_overall": [item for item, _ in away_overall],
            "away_team_away": [item for item, _ in away_away],
            "head_to_head_home_perspective": [item for item, _ in h2h],
            "competition": competition_rows,
        }
        assembled.append({
            "target_match_id": target_id,
            "target_kickoff_utc": _iso(cutoff),
            "competition_id": target.competition_id,
            "home_team_id": home_id,
            "away_team_id": away_id,
            "feature_version": "historical-pit-assembly-v1",
            "features": features,
            "provenance": {key: provenance(value) for key, value in sample_map.items()},
            "source_match_count": len(history),
        })

    fingerprint_payload = {
        "assembly_schema": "omegaplus-point-in-time-feature-assembly-v1",
        "eligibility_dataset_fingerprint": parent_fingerprint,
        "target_match_ids": list(target_match_ids),
        "team_window": team_window,
        "competition_window": competition_window,
        "feature_rows": assembled,
    }
    encoded = json.dumps(fingerprint_payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return {
        "assembly_schema": "omegaplus-point-in-time-feature-assembly-v1",
        "assembly_fingerprint": hashlib.sha256(encoded).hexdigest(),
        "eligibility_dataset_fingerprint": parent_fingerprint,
        "target_count": len(assembled),
        "feature_rows": assembled,
        "training_examples_built": False,
        "model_training_authorized": False,
        "production_ready": False,
        "limitations": [
            "Features are assembled independently at each target kickoff.",
            "Only eligible source matches available strictly before the target kickoff are used.",
            "The target match and all equal-time, later, unavailable, or ineligible matches are excluded.",
            "Target outcomes are not emitted in feature rows.",
            "This does not build labels, train models, generate forecasts, or authorize production use.",
        ],
    }

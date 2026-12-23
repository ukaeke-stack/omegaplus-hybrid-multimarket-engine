"""Deterministic, value-bearing snapshots for pre-match feature datasets.

A matching SHA-256 digest detects later changes to the serialized snapshot. It
does not authenticate upstream providers, prove historical feature availability,
or establish immutable storage/holdout custody.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import math
import re

SNAPSHOT_SCHEMA = "omegaplus-feature-values-v1"
SNAPSHOT_SCHEMA_V2 = "omegaplus-feature-values-v2"
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


@dataclass(frozen=True, slots=True)
class FeatureValueSnapshot:
    """Canonical serialized feature inputs plus their content digest."""

    payload_json: str
    sha256: str

    def as_dict(self) -> dict[str, object]:
        """Return a detached decoded copy of the snapshot payload."""
        return json.loads(self.payload_json)


def _required_text(value: object, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a non-empty string")
    return value.strip()


_FORBIDDEN_FEATURE_KEYS = {
    "targetover25", "target", "label", "outcome", "result",
    "score", "fulltimescore", "ftscore", "ftresult", "finalscore",
    "homegoals", "awaygoals", "totalgoals", "homescore", "awayscore",
    "fulltimeresult", "matchresult", "matchscore",
}


def _reject_outcome_fields(value: object, field: str) -> None:
    """Reject outcome/label fields even when nested inside feature objects."""
    if isinstance(value, Mapping):
        for key, item in value.items():
            normalized_key = "".join(character for character in key.casefold() if character.isalnum()) if isinstance(key, str) else ""
            if normalized_key in _FORBIDDEN_FEATURE_KEYS:
                raise ValueError(f"{field}.{key} contains a forbidden outcome or label field")
            _reject_outcome_fields(item, f"{field}.{key}")
    elif isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)):
        for index, item in enumerate(value):
            _reject_outcome_fields(item, f"{field}[{index}]")


def _canonical_value(value: object, field: str) -> object:
    """Validate and detach JSON-compatible feature values recursively."""
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError(f"{field} contains a non-finite number")
        return value
    if isinstance(value, Mapping):
        normalized: dict[str, object] = {}
        for key, item in value.items():
            if not isinstance(key, str) or not key:
                raise ValueError(f"{field} contains a non-string or empty object key")
            normalized[key] = _canonical_value(item, f"{field}.{key}")
        return normalized
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)):
        return [
            _canonical_value(item, f"{field}[{index}]")
            for index, item in enumerate(value)
        ]
    raise ValueError(f"{field} contains a value that is not JSON-compatible")


def _aware_timestamp(value: object, field: str) -> str:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be a timezone-aware datetime")
    # The field is explicitly named kickoff_utc: normalize equivalent instants
    # to UTC so equivalent offsets cannot produce different snapshot digests.
    return value.astimezone(timezone.utc).isoformat()


def _digest(payload_json: str) -> str:
    return hashlib.sha256(payload_json.encode("utf-8")).hexdigest()


def build_feature_value_snapshot(
    examples: Sequence[object],
    *,
    dataset_id: str,
    feature_generation_version: str,
    source_dataset_sha256: str,
) -> FeatureValueSnapshot:
    """Freeze the actual feature values used for each pre-match example.

    Outcome labels and final scores are intentionally excluded from model
    inputs. Each example must expose match_id, kickoff_utc, competition_id,
    home_team, away_team and features attributes, as FeatureExample does.
    """
    dataset_id = _required_text(dataset_id, "dataset_id")
    generation = _required_text(feature_generation_version, "feature_generation_version")
    if not isinstance(source_dataset_sha256, str) or not _SHA256_RE.fullmatch(source_dataset_sha256):
        raise ValueError("source_dataset_sha256 must be a lowercase SHA-256 hex digest")
    if not isinstance(examples, Sequence) or isinstance(examples, (str, bytes, bytearray)) or not examples:
        raise ValueError("examples must be a non-empty sequence")

    scope_enabled = any(getattr(example, "sport_id", None) is not None for example in examples)
    frozen_examples: list[dict[str, object]] = []
    seen_ids: set[tuple[str, ...]] = set()
    for index, example in enumerate(examples):
        try:
            match_id = _required_text(example.match_id, f"examples[{index}].match_id")
            kickoff = _aware_timestamp(example.kickoff_utc, f"examples[{index}].kickoff_utc")
            competition_id = _required_text(
                example.competition_id, f"examples[{index}].competition_id")
            home_team = _required_text(example.home_team, f"examples[{index}].home_team")
            away_team = _required_text(example.away_team, f"examples[{index}].away_team")
            features = example.features
        except AttributeError as exc:
            raise ValueError(f"examples[{index}] is missing a required feature-example field") from exc
        sport_id = getattr(example, "sport_id", None)
        if scope_enabled:
            if not isinstance(sport_id, str) or not sport_id.strip():
                raise ValueError("sport_id must be explicit on every example in a sport-scoped snapshot")
            from omegaplus_engine.sports.catalog import SPORTS
            try:
                SPORTS.get(sport_id)
            except KeyError as exc:
                raise ValueError(f"unknown sport_id {sport_id!r} in feature snapshot") from exc
            identity = (sport_id, match_id)
        else:
            identity = (match_id,)
        if identity in seen_ids:
            if scope_enabled:
                raise ValueError(f"duplicate (sport_id, match_id) identity: {identity}")
            raise ValueError(f"duplicate match_id in feature snapshot: {match_id}")
        seen_ids.add(identity)
        if not isinstance(features, Mapping) or not features:
            raise ValueError(f"examples[{index}].features must be a non-empty mapping")
        _reject_outcome_fields(features, f"examples[{index}].features")
        frozen_row = {
            "match_id": match_id,
            "kickoff_utc": kickoff,
            "competition_id": competition_id,
            "home_team": home_team,
            "away_team": away_team,
            "features": _canonical_value(features, f"examples[{index}].features"),
        }
        if scope_enabled:
            frozen_row["sport_id"] = sport_id
        frozen_examples.append(frozen_row)

    frozen_examples.sort(key=lambda item: (
        item["kickoff_utc"], item.get("sport_id", ""), item["match_id"]
    ))
    payload = {
        "snapshot_schema": SNAPSHOT_SCHEMA_V2 if scope_enabled else SNAPSHOT_SCHEMA,
        "dataset_id": dataset_id,
        "feature_generation_version": generation,
        "source_dataset_sha256": source_dataset_sha256,
        "example_count": len(frozen_examples),
        "examples": frozen_examples,
    }
    encoded = json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    return FeatureValueSnapshot(payload_json=encoded, sha256=_digest(encoded))


def verify_feature_value_snapshot(
    snapshot: FeatureValueSnapshot,
    *,
    expected_sha256: str | None = None,
) -> None:
    """Raise ValueError if payload encoding, schema, or expected digest differs."""
    if not isinstance(snapshot, FeatureValueSnapshot):
        raise ValueError("snapshot must be a FeatureValueSnapshot")
    if not isinstance(snapshot.payload_json, str) or not isinstance(snapshot.sha256, str):
        raise ValueError("snapshot payload and digest must be strings")
    actual = _digest(snapshot.payload_json)
    if not _SHA256_RE.fullmatch(snapshot.sha256) or actual != snapshot.sha256:
        raise ValueError("feature snapshot SHA-256 verification failed")
    try:
        payload = json.loads(snapshot.payload_json)
    except json.JSONDecodeError as exc:
        raise ValueError("feature snapshot payload is not valid JSON") from exc
    if not isinstance(payload, dict) or payload.get("snapshot_schema") not in {SNAPSHOT_SCHEMA, SNAPSHOT_SCHEMA_V2}:
        raise ValueError("unsupported feature snapshot schema")
    scoped_schema = payload.get("snapshot_schema") == SNAPSHOT_SCHEMA_V2
    if expected_sha256 is not None:
        if not isinstance(expected_sha256, str) or not _SHA256_RE.fullmatch(expected_sha256):
            raise ValueError("expected_sha256 must be a lowercase SHA-256 hex digest")
        if actual != expected_sha256:
            raise ValueError("feature snapshot does not match expected SHA-256")
    canonical = json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    if canonical != snapshot.payload_json:
        raise ValueError("feature snapshot payload is not canonically encoded")

    required_payload_keys = {
        "snapshot_schema", "dataset_id", "feature_generation_version",
        "source_dataset_sha256", "example_count", "examples",
    }
    if set(payload) != required_payload_keys:
        raise ValueError("feature snapshot payload has missing or unexpected fields")
    _required_text(payload["dataset_id"], "dataset_id")
    _required_text(payload["feature_generation_version"], "feature_generation_version")
    source_digest = payload["source_dataset_sha256"]
    if not isinstance(source_digest, str) or not _SHA256_RE.fullmatch(source_digest):
        raise ValueError("source_dataset_sha256 must be a lowercase SHA-256 hex digest")
    count = payload["example_count"]
    rows = payload["examples"]
    if isinstance(count, bool) or not isinstance(count, int) or count < 1:
        raise ValueError("example_count must be a positive integer")
    if not isinstance(rows, list) or not rows or count != len(rows):
        raise ValueError("example_count must match a non-empty examples list")

    seen_ids: set[tuple[str, ...]] = set()
    sort_keys: list[tuple[str, ...]] = []
    required_example_keys = {
        "match_id", "kickoff_utc", "competition_id", "home_team", "away_team", "features",
    }
    if scoped_schema:
        required_example_keys.add("sport_id")
    for index, row in enumerate(rows):
        if not isinstance(row, dict) or set(row) != required_example_keys:
            raise ValueError(f"examples[{index}] has missing or unexpected fields")
        match_id = _required_text(row["match_id"], f"examples[{index}].match_id")
        if scoped_schema:
            sport_id = _required_text(row["sport_id"], f"examples[{index}].sport_id")
            from omegaplus_engine.sports.catalog import SPORTS
            try:
                SPORTS.get(sport_id)
            except KeyError as exc:
                raise ValueError(f"unknown sport_id {sport_id!r} in feature snapshot") from exc
            identity = (sport_id, match_id)
        else:
            identity = (match_id,)
        if identity in seen_ids:
            if scoped_schema:
                raise ValueError(f"duplicate (sport_id, match_id) identity: {identity}")
            raise ValueError(f"duplicate match_id in feature snapshot: {match_id}")
        seen_ids.add(identity)
        kickoff_text = row["kickoff_utc"]
        if not isinstance(kickoff_text, str):
            raise ValueError(f"examples[{index}].kickoff_utc must be a string")
        try:
            kickoff = datetime.fromisoformat(kickoff_text)
        except ValueError as exc:
            raise ValueError(f"examples[{index}].kickoff_utc is invalid") from exc
        if kickoff.tzinfo is None or kickoff.utcoffset() is None:
            raise ValueError(f"examples[{index}].kickoff_utc must be timezone-aware")
        if kickoff.astimezone(timezone.utc).isoformat() != kickoff_text:
            raise ValueError(f"examples[{index}].kickoff_utc must be normalized to UTC")
        _required_text(row["competition_id"], f"examples[{index}].competition_id")
        _required_text(row["home_team"], f"examples[{index}].home_team")
        _required_text(row["away_team"], f"examples[{index}].away_team")
        if not isinstance(row["features"], dict) or not row["features"]:
            raise ValueError(f"examples[{index}].features must be a non-empty object")
        _reject_outcome_fields(row["features"], f"examples[{index}].features")
        _canonical_value(row["features"], f"examples[{index}].features")
        sort_keys.append((kickoff_text, row.get("sport_id", ""), match_id))
    if sort_keys != sorted(sort_keys):
        raise ValueError("feature snapshot examples are not in canonical kickoff order")

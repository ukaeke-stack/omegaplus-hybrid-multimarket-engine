"""Normalize explicitly mapped captured JSON observations into canonical CSV.

No provider-specific field names are guessed. The operator supplies a mapping
for the provider's documented JSON shape; source and retrieval provenance come
from the immutable capture ledger, not from the provider payload.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
from pathlib import Path
import tempfile
from typing import Any

from omegaplus_engine.data.observation_ledger import ObservationLedger

_HISTORY_FIELDS = (
    "match_id", "kickoff_utc", "competition", "home_team", "away_team",
    "home_goals", "away_goals", "source", "retrieved_at_utc",
)
_FIXTURE_FIELDS = (
    "fixture_id", "kickoff_utc", "competition", "home_team", "away_team",
    "source", "retrieved_at_utc", "status",
)
_ALLOWED_MAPPING_KEYS = {
    "fixture_id", "kickoff_utc", "competition", "home_team", "away_team",
    "home_goals", "away_goals", "status",
}


def _required(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a non-empty string")
    return value.strip()


def _utc(value: Any, field: str) -> str:
    from datetime import datetime, timezone
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be an ISO-8601 timestamp")
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"{field} must be a valid ISO-8601 timestamp") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{field} must include a timezone")
    return parsed.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _value_at(record: Any, dotted_path: str, field: str) -> Any:
    current = record
    for segment in dotted_path.split("."):
        if not segment:
            raise ValueError(f"mapping for {field} contains an empty path segment")
        if not isinstance(current, dict) or segment not in current:
            raise ValueError(f"provider payload is missing mapped field {field} at {dotted_path}")
        current = current[segment]
    return current


def _nonnegative_int(value: Any, field: str) -> int:
    if isinstance(value, bool):
        raise ValueError(f"{field} must be a non-negative integer")
    try:
        parsed = int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field} must be a non-negative integer") from exc
    if parsed < 0 or str(value).strip() not in {str(parsed), f"{parsed}.0"}:
        raise ValueError(f"{field} must be a non-negative integer")
    return parsed


def _load_mapping(path: Path, kind: str) -> tuple[str, dict[str, str]]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError("unable to read provider field mapping JSON") from exc
    if not isinstance(payload, dict):
        raise ValueError("provider field mapping must be a JSON object")
    collection_path = payload.get("records_path", "")
    if not isinstance(collection_path, str):
        raise ValueError("records_path must be a dotted JSON path string")
    fields = payload.get("fields")
    if not isinstance(fields, dict):
        raise ValueError("fields must be an object mapping canonical names to provider JSON paths")
    required = set(_ALLOWED_MAPPING_KEYS)
    if kind == "history":
        required = {"fixture_id", "kickoff_utc", "competition", "home_team", "away_team", "home_goals", "away_goals"}
    else:
        required = {"fixture_id", "kickoff_utc", "competition", "home_team", "away_team", "status"}
    missing = sorted(required - set(fields))
    if missing:
        raise ValueError(f"provider field mapping missing: {', '.join(missing)}")
    unknown = sorted(set(fields) - _ALLOWED_MAPPING_KEYS)
    if unknown:
        raise ValueError(f"provider field mapping contains unsupported keys: {', '.join(unknown)}")
    normalized = {}
    for key, value in fields.items():
        normalized[key] = _required(value, f"fields.{key}")
    return collection_path, normalized


def normalize_captured_observations(
    *,
    ledger_path: str | Path,
    observation_ids: list[int],
    kind: str,
    mapping_json: str | Path,
    output_csv: str | Path,
) -> dict:
    """Convert captured, rights-authorized JSON observations into canonical rows."""
    if kind not in {"history", "fixtures"}:
        raise ValueError("kind must be 'history' or 'fixtures'")
    if not observation_ids or any(isinstance(x, bool) or not isinstance(x, int) or x < 1 for x in observation_ids):
        raise ValueError("observation_ids must contain positive integers")
    if len(set(observation_ids)) != len(observation_ids):
        raise ValueError("observation_ids must be unique")
    ledger_file, mapping_file, output_file = map(Path, (ledger_path, mapping_json, output_csv))
    if output_file.resolve() in {ledger_file.resolve(), mapping_file.resolve()}:
        raise ValueError("output_csv must not overwrite the observation ledger or mapping file")
    records_path, fields = _load_mapping(mapping_file, kind)
    ledger = ObservationLedger(ledger_file)
    rows = []
    seen_ids: set[str] = set()
    source_ids: set[str] = set()
    fingerprints = []

    for observation_id in observation_ids:
        observation = ledger.get_observation(observation_id)
        if observation["response_status"] is None or not 200 <= observation["response_status"] < 300:
            raise ValueError(f"observation {observation_id} is not a successful HTTP response")
        if not observation["approval_reference"] or not observation["rights_review_reference"]:
            raise ValueError(f"observation {observation_id} lacks authorization provenance")
        raw = bytes(observation["raw_payload"])
        digest = hashlib.sha256(raw).hexdigest()
        if digest != observation["payload_sha256"]:
            raise ValueError(f"observation {observation_id} raw payload fingerprint mismatch")
        try:
            document = json.loads(raw)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError(f"observation {observation_id} is not a valid JSON payload") from exc
        collection = _value_at(document, records_path, "records_path") if records_path else document
        if not isinstance(collection, list) or not collection:
            raise ValueError(f"observation {observation_id} mapped collection must be a non-empty JSON array")
        source = _required(observation["source_name"], "observation source_name")
        retrieved = _utc(observation["observed_at_utc"], "observation observed_at_utc")
        source_ids.add(source)
        fingerprints.append(digest)

        for index, item in enumerate(collection):
            if not isinstance(item, dict):
                raise ValueError(f"observation {observation_id} record {index} must be a JSON object")
            prefix = f"observation {observation_id} record {index}"
            fixture_id = _required(_value_at(item, fields["fixture_id"], "fixture_id"), f"{prefix}.fixture_id")
            if fixture_id in seen_ids:
                raise ValueError(f"duplicate fixture ID across captured observations: {fixture_id}")
            seen_ids.add(fixture_id)
            row = {
                "kickoff_utc": _utc(_value_at(item, fields["kickoff_utc"], "kickoff_utc"), f"{prefix}.kickoff_utc"),
                "competition": _required(_value_at(item, fields["competition"], "competition"), f"{prefix}.competition"),
                "home_team": _required(_value_at(item, fields["home_team"], "home_team"), f"{prefix}.home_team"),
                "away_team": _required(_value_at(item, fields["away_team"], "away_team"), f"{prefix}.away_team"),
                "source": source,
                "retrieved_at_utc": retrieved,
            }
            if kind == "history":
                row.update({
                    "match_id": fixture_id,
                    "home_goals": _nonnegative_int(_value_at(item, fields["home_goals"], "home_goals"), f"{prefix}.home_goals"),
                    "away_goals": _nonnegative_int(_value_at(item, fields["away_goals"], "away_goals"), f"{prefix}.away_goals"),
                })
            else:
                row.update({
                    "fixture_id": fixture_id,
                    "status": _required(_value_at(item, fields["status"], "status"), f"{prefix}.status").casefold(),
                })
            rows.append(row)

    columns = _HISTORY_FIELDS if kind == "history" else _FIXTURE_FIELDS
    output_file.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", newline="", dir=output_file.parent,
            prefix=f".{output_file.name}.", suffix=".tmp", delete=False,
        ) as handle:
            temporary = Path(handle.name)
            writer = csv.DictWriter(handle, fieldnames=columns, extrasaction="ignore")
            writer.writeheader()
            writer.writerows(rows)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, output_file)
        temporary = None
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)

    return {
        "kind": kind,
        "records_written": len(rows),
        "observations_read": len(observation_ids),
        "source_ids": sorted(source_ids),
        "payload_sha256": fingerprints,
        "output_csv": str(output_file),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="omegaplus-normalize-capture",
        description="Normalize explicitly mapped, authorized raw JSON observations to canonical CSV.",
    )
    parser.add_argument("--ledger", required=True)
    parser.add_argument("--observation-id", required=True, action="append", type=int)
    parser.add_argument("--kind", choices=("history", "fixtures"), required=True)
    parser.add_argument("--mapping", required=True, help="Explicit provider JSON field mapping")
    parser.add_argument("--output", required=True, help="Canonical CSV output path")
    args = parser.parse_args(argv)
    try:
        result = normalize_captured_observations(
            ledger_path=args.ledger,
            observation_ids=args.observation_id,
            kind=args.kind,
            mapping_json=args.mapping,
            output_csv=args.output,
        )
    except (OSError, ValueError, TypeError, KeyError) as exc:
        parser.exit(2, f"Normalization failed: {exc}\n")
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

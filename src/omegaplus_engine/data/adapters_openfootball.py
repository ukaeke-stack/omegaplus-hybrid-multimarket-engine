"""Explicit, date-only bridge from OpenFootball batch JSONL to canonical v2.

Football.TXT kickoff values are source-local and have no verified IANA zone.
This adapter therefore never assigns them UTC. The original JSONL remains the
lossless source-native sidecar for local kickoff strings and source line data.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote

from omegaplus_engine.data.schema_v2 import CanonicalMatchV2, write_v2_snapshot

SOURCE_ID = "openfootball_world"


def convert_rows(
    rows: list[dict[str, object]],
    *,
    competition_metadata: dict[str, dict[str, str]],
    commit: str,
    retrieved_at_utc: datetime,
    upstream_licence: str,
    repository_url: str = "https://github.com/openfootball/world",
) -> list[CanonicalMatchV2]:
    """Convert only rows with explicit competition metadata and licence label."""
    if len(commit) != 40 or any(c not in "0123456789abcdef" for c in commit):
        raise ValueError("commit must be a full lowercase immutable Git commit SHA")
    if retrieved_at_utc.tzinfo is None or retrieved_at_utc.utcoffset() is None:
        raise ValueError("retrieved_at_utc must be timezone-aware")
    if not upstream_licence.strip():
        raise ValueError("upstream_licence must be explicitly supplied after review")
    if not repository_url.startswith("https://"):
        raise ValueError("repository_url must use HTTPS")

    converted: list[CanonicalMatchV2] = []
    seen_ids: set[str] = set()
    for index, row in enumerate(rows, start=1):
        competition = str(row.get("competition") or "").strip()
        metadata = competition_metadata.get(competition)
        if metadata is None:
            raise ValueError(f"row {index}: no reviewed metadata for competition {competition!r}")
        for required in ("competition_id", "country", "season"):
            if not str(metadata.get(required) or "").strip():
                raise ValueError(f"row {index}: competition metadata requires {required}")
        if row.get("timezone_status") != "unknown_source_local_timezone":
            raise ValueError(f"row {index}: unexpected timezone status")
        local_value = str(row.get("kickoff_local") or "")
        try:
            match_date = datetime.fromisoformat(local_value).date()
        except ValueError as exc:
            raise ValueError(f"row {index}: kickoff_local must contain an ISO calendar date") from exc
        home, away = str(row.get("home_team") or "").strip(), str(row.get("away_team") or "").strip()
        if not home or not away or home.casefold() == away.casefold():
            raise ValueError(f"row {index}: invalid home/away team identity")
        home_goals, away_goals = row.get("home_goals"), row.get("away_goals")
        if not isinstance(home_goals, int) or isinstance(home_goals, bool) or home_goals < 0:
            raise ValueError(f"row {index}: invalid home_goals")
        if not isinstance(away_goals, int) or isinstance(away_goals, bool) or away_goals < 0:
            raise ValueError(f"row {index}: invalid away_goals")
        source_row_id = str(row.get("match_id") or "").strip()
        source_path = str(row.get("source_path") or "").strip()
        source_line = row.get("source_line")
        if not source_row_id or not source_path or not isinstance(source_line, int):
            raise ValueError(f"row {index}: missing source row provenance")
        match_id = f"of-{source_row_id}"
        if match_id in seen_ids:
            raise ValueError(f"row {index}: duplicate source match identity")
        seen_ids.add(match_id)
        encoded_path = quote(source_path, safe="/")
        source_url = f"{repository_url.rstrip('/')}/blob/{commit}/{encoded_path}#L{source_line}"
        converted.append(CanonicalMatchV2(
            match_id=match_id,
            competition_id=metadata["competition_id"].strip(),
            competition_name=competition,
            country=metadata["country"].strip(),
            season=metadata["season"].strip(),
            round=None,
            match_date=match_date,
            kickoff_utc=None,
            date_precision="date",
            home_team=home,
            away_team=away,
            home_goals=home_goals,
            away_goals=away_goals,
            source=SOURCE_ID,
            retrieved_at_utc=retrieved_at_utc.astimezone(timezone.utc),
            upstream_source="OpenFootball World",
            upstream_source_url=source_url,
            upstream_licence=upstream_licence.strip(),
        ))
    if not converted:
        raise ValueError("no OpenFootball rows supplied for canonical conversion")
    return converted


def _parse_retrieved_at(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("--retrieved-at must include a timezone")
    return parsed


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="omegaplus-canonicalize-openfootball",
        description="Convert OpenFootball batch JSONL to canonical v2 without guessing timezone.",
    )
    parser.add_argument("--input", required=True, help="Batch importer JSONL output")
    parser.add_argument("--manifest", required=True, help="Batch importer acquisition manifest")
    parser.add_argument("--competition-map", required=True, help="Reviewed JSON competition metadata map")
    parser.add_argument("--retrieved-at", required=True, help="Explicit ISO-8601 retrieval timestamp with timezone")
    parser.add_argument("--upstream-licence", required=True, help="Reviewed source licence label")
    parser.add_argument("--output", required=True, help="Canonical v2 CSV output")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        manifest = json.loads(Path(args.manifest).read_text(encoding="utf-8"))
        mapping = json.loads(Path(args.competition_map).read_text(encoding="utf-8"))
        rows = [
            json.loads(line)
            for line in Path(args.input).read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        records = convert_rows(
            rows,
            competition_metadata=mapping,
            commit=str(manifest.get("commit") or ""),
            retrieved_at_utc=_parse_retrieved_at(args.retrieved_at),
            upstream_licence=args.upstream_licence,
        )
        write_v2_snapshot(records, args.output)
    except (OSError, UnicodeError, json.JSONDecodeError, ValueError, TypeError) as exc:
        print(f"OpenFootball canonical conversion failed: {exc}", file=sys.stderr)
        return 2
    print(json.dumps({
        "schema_version": "canonical-match-v2",
        "source": SOURCE_ID,
        "records_written": len(records),
        "date_precision": "date",
        "kickoff_utc": "not_assigned",
        "timezone_conversion": "not_performed",
        "source_native_jsonl_retained": True,
        "training_eligibility": "requires_separate_licence_approval",
        "output": str(args.output),
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

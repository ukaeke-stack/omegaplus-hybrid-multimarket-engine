"""Pinned Football Charts acquisition and fail-closed quality audit.

This module never assigns result-publication timestamps. It preserves the raw CSV
and emits a separate audit/quarantine report; it does not authorize model training.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import urllib.request
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

REPOSITORY = "Damir81/football-charts-results-goal-timing"
REVISION = "58fb2c95c88635843e68639cad13d20d6f4b315d"
FILENAME = "football_charts_matches.csv"
SOURCE_URL = (
    f"https://huggingface.co/datasets/{REPOSITORY}/resolve/{REVISION}/{FILENAME}"
)
DATASET_CARD = f"https://huggingface.co/datasets/{REPOSITORY}/tree/{REVISION}"
DOI = "10.5281/zenodo.22295583"
LICENSE = "CC BY 4.0"
ATTRIBUTION = "Football Charts (Damir Devetak), https://www.football-charts.com/dataset, DOI: 10.5281/zenodo.22295583"
EXPECTED_COLUMNS = (
    "league", "league_name", "country", "season", "match_date", "time",
    "kickoff_utc", "home_team", "away_team", "ht_result", "ft_result",
    "home_goals", "away_goals", "total_goals", "result", "first_goal_time",
    "all_goal_times",
)
SCORE = re.compile(r"^(0|[1-9][0-9]*):(0|[1-9][0-9]*)$")
GOAL_MINUTE = re.compile(r"^[0-9]{1,3}$")
MAX_BYTES = 25 * 1024 * 1024
EXPECTED_RAW_SHA256 = "08d1a0863d703550fe6e7fb1ef9faed4ea3cea95c664012373b1a1e1f159be10"


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def acquire(output: str | Path, *, timeout: int = 60) -> dict:
    destination = Path(output)
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists():
        raise FileExistsError(destination)
    request = urllib.request.Request(
        SOURCE_URL,
        headers={"User-Agent": "OMEGAPLUS-Research-Acquisition/1.0"},
    )
    temporary = destination.with_name(destination.name + ".partial")
    if temporary.exists():
        raise FileExistsError(temporary)
    digest = hashlib.sha256()
    size = 0
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response, temporary.open("xb") as target:
            while chunk := response.read(1024 * 1024):
                size += len(chunk)
                if size > MAX_BYTES:
                    raise ValueError("dataset exceeds the configured 25 MiB safety limit")
                digest.update(chunk)
                target.write(chunk)
        if size == 0:
            raise ValueError("downloaded dataset is empty")
        actual_sha256 = digest.hexdigest()
        if actual_sha256 != EXPECTED_RAW_SHA256:
            raise ValueError("downloaded dataset SHA-256 does not match the pinned source digest")
        temporary.replace(destination)
    except Exception:
        temporary.unlink(missing_ok=True)
        raise
    return {
        "repository": REPOSITORY,
        "revision": REVISION,
        "filename": FILENAME,
        "source_url": SOURCE_URL,
        "dataset_card": DATASET_CARD,
        "doi": DOI,
        "license": LICENSE,
        "required_attribution": ATTRIBUTION,
        "acquired_at_utc": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "raw_file": str(destination),
        "raw_bytes": size,
        "raw_sha256": digest.hexdigest(),
        "processing_status": "raw_acquired_audit_pending",
        "forecast_authorization": "not_granted",
        "training_eligibility": "not_approved",
    }


def _score(value: str) -> tuple[int, int] | None:
    match = SCORE.fullmatch(value or "")
    return (int(match.group(1)), int(match.group(2))) if match else None


def audit(csv_path: str | Path, output_prefix: str | Path) -> dict:
    source = Path(csv_path)
    prefix = Path(output_prefix)
    prefix.parent.mkdir(parents=True, exist_ok=True)
    quality_path = prefix.with_suffix(".quality.json")
    quarantine_path = prefix.with_suffix(".quarantine.jsonl")
    manifest_path = prefix.with_suffix(".manifest.json")
    if any(path.exists() for path in (quality_path, quarantine_path, manifest_path)):
        raise FileExistsError("one or more audit outputs already exist")

    counts = Counter()
    leagues: set[str] = set()
    countries: set[str] = set()
    seasons: set[str] = set()
    seen: dict[tuple[str, str, str, str, str], tuple[str, int, dict]] = {}
    duplicates = []
    conflicts = []
    quarantine_by_line: dict[int, dict] = {}
    quarantine_reasons = Counter()
    kickoff_valid = 0
    kickoff_missing = 0
    kickoff_invalid = 0
    kickoff_date_mismatch = 0
    result_timestamp_fields = 0
    timing_present = 0
    timing_missing = 0
    timing_count_mismatch = 0
    total_rows = 0

    with source.open("r", encoding="utf-8-sig", newline="") as handle, quarantine_path.open("x", encoding="utf-8") as qout:
        reader = csv.DictReader(handle)
        if tuple(reader.fieldnames or ()) != EXPECTED_COLUMNS:
            raise ValueError("source CSV header does not match the pinned reviewed schema")
        for line, row in enumerate(reader, start=2):
            total_rows += 1
            errors: list[str] = []
            for field in ("league", "league_name", "country", "season", "match_date", "home_team", "away_team"):
                if not (row.get(field) or "").strip():
                    errors.append(f"missing_{field}")
            leagues.add(row["league"])
            countries.add(row["country"])
            seasons.add(row["season"])

            kickoff = (row.get("kickoff_utc") or "").strip()
            if not kickoff:
                kickoff_missing += 1
                errors.append("missing_kickoff_utc")
            else:
                try:
                    parsed = datetime.fromisoformat(kickoff.replace("Z", "+00:00"))
                    if parsed.tzinfo is None or parsed.utcoffset() is None:
                        raise ValueError("timezone missing")
                    kickoff_valid += 1
                    if parsed.astimezone(timezone.utc).date().isoformat() != row["match_date"]:
                        kickoff_date_mismatch += 1
                        errors.append("match_date_utc_mismatch")
                except ValueError:
                    kickoff_invalid += 1
                    errors.append("invalid_kickoff_utc")

            try:
                match_day = datetime.strptime(row["match_date"], "%Y-%m-%d").date()
                if match_day.isoformat() != row["match_date"]:
                    raise ValueError
            except ValueError:
                errors.append("invalid_match_date")

            home = row.get("home_goals", "")
            away = row.get("away_goals", "")
            total = row.get("total_goals", "")
            try:
                if not home.isdigit() or not away.isdigit() or not total.isdigit():
                    raise ValueError
                hg, ag, tg = int(home), int(away), int(total)
                if hg + ag != tg:
                    errors.append("total_goals_mismatch")
            except ValueError:
                hg = ag = -1
                errors.append("invalid_goal_counts")

            ft = _score(row.get("ft_result", ""))
            ht = _score(row.get("ht_result", ""))
            if ft is None or (hg, ag) != ft:
                errors.append("full_time_score_mismatch")
            ht_raw = (row.get("ht_result") or "").strip()
            if not ht_raw:
                errors.append("missing_half_time_score")
            elif ht is None or (hg >= 0 and ag >= 0 and (ht[0] > hg or ht[1] > ag)):
                errors.append("invalid_half_time_score")
            expected_result = "H" if hg > ag else "A" if ag > hg else "D"
            if hg >= 0 and ag >= 0 and row.get("result") != expected_result:
                errors.append("result_code_mismatch")

            timing = (row.get("all_goal_times") or "").strip()
            if timing:
                timing_present += 1
                parts = timing.split(",")
                if any(not GOAL_MINUTE.fullmatch(part.strip()) for part in parts):
                    errors.append("invalid_goal_minute_list")
                elif hg >= 0 and ag >= 0 and len(parts) != hg + ag:
                    timing_count_mismatch += 1
                    errors.append("goal_minute_count_mismatch")
            else:
                timing_missing += 1

            key = (
                row.get("league", "").casefold(),
                row.get("season", "").casefold(),
                row.get("match_date", ""),
                row.get("home_team", "").casefold(),
                row.get("away_team", "").casefold(),
            )
            score_pair = row.get("ft_result", "")
            if key in seen:
                previous_score, previous_line, previous_row = seen[key]
                record = {"key": list(key), "first_line": previous_line, "duplicate_line": line,
                          "first_score": previous_score, "duplicate_score": score_pair}
                duplicates.append(record)
                if previous_score != score_pair:
                    conflicts.append(record)
                prior = quarantine_by_line.setdefault(previous_line, {
                    "source_line": previous_line, "reasons": [], "raw_row": previous_row,
                })
                prior["reasons"].append("duplicate_fixture_identity")
                errors.append("duplicate_fixture_identity")
            else:
                seen[key] = (score_pair, line, dict(row))

            if errors:
                quarantine_by_line[line] = {
                    "source_line": line, "reasons": sorted(set(errors)), "raw_row": row,
                }

        for line in sorted(quarantine_by_line):
            entry = quarantine_by_line[line]
            entry["reasons"] = sorted(set(entry["reasons"]))
            quarantine_reasons.update(entry["reasons"])
            qout.write(json.dumps(entry, ensure_ascii=False, sort_keys=True) + "\n")

    quarantine_count = len(quarantine_by_line)
    quality = {
        "dataset": REPOSITORY,
        "revision": REVISION,
        "raw_sha256": _sha256(source),
        "row_count": total_rows,
        "league_count": len(leagues),
        "country_count": len(countries),
        "season_count": len(seasons),
        "kickoff_utc_valid": kickoff_valid,
        "kickoff_utc_missing": kickoff_missing,
        "kickoff_utc_invalid": kickoff_invalid,
        "kickoff_date_mismatch": kickoff_date_mismatch,
        "goal_timing_present": timing_present,
        "goal_timing_missing": timing_missing,
        "goal_timing_count_mismatch": timing_count_mismatch,
        "duplicate_fixture_groups_or_rows": len(duplicates),
        "duplicate_fixture_rows_quarantined": sum("duplicate_fixture_identity" in item["reasons"] for item in quarantine_by_line.values()),
        "quarantine_reason_counts": dict(sorted(quarantine_reasons.items())),
        "score_conflicts": conflicts,
        "duplicate_details": duplicates,
        "quarantined_rows": quarantine_count,
        "result_publication_timestamp_field_count": result_timestamp_fields,
        "strict_chronological_readiness": False,
        "strict_readiness_blockers": [
            "No row-level result-publication/first-observed availability timestamp is present in the source schema.",
            "Dataset release/acquisition timestamps are not substitutes for per-result availability.",
            "No independent expected-fixture inventory has been supplied to prove completeness.",
        ],
        "training_eligibility": "not_approved",
        "forecast_authorization": "not_granted",
    }
    quality_path.write_text(json.dumps(quality, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    manifest = {
        "dataset": REPOSITORY,
        "revision": REVISION,
        "source_url": SOURCE_URL,
        "doi": DOI,
        "license": LICENSE,
        "required_attribution": ATTRIBUTION,
        "acquired_at_utc": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "raw_sha256": quality["raw_sha256"],
        "quality_report": str(quality_path),
        "quality_report_sha256": _sha256(quality_path),
        "quarantine": str(quarantine_path),
        "quarantine_sha256": _sha256(quarantine_path),
        "row_count": total_rows,
        "training_eligibility": "not_approved",
        "forecast_authorization": "not_granted",
    }
    manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return quality


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", required=True)
    args = parser.parse_args()
    directory = Path(args.output_dir)
    directory.mkdir(parents=True, exist_ok=True)
    raw = directory / FILENAME
    manifest = acquire(raw)
    report = audit(raw, directory / "football-charts")
    quality_path = directory / "football-charts.quality.json"
    quarantine_path = directory / "football-charts.quarantine.jsonl"
    manifest.update({
        "processing_status": "acquired_and_audited",
        "quality_report": str(quality_path),
        "quality_report_sha256": _sha256(quality_path),
        "quarantine": str(quarantine_path),
        "quarantine_sha256": _sha256(quarantine_path),
        "quarantined_rows": report["quarantined_rows"],
        "strict_chronological_readiness": report["strict_chronological_readiness"],
    })
    manifest_path = directory / "acquisition.manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({"acquisition": manifest, "audit": report}, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

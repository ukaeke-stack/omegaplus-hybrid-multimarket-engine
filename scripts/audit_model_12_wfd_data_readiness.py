"""Audit WFD records for strict chronological benchmark readiness.

This is a data-readiness audit only. It does not fit a model, infer missing
publication times, or relax the source/licence eligibility policy.
"""
from __future__ import annotations

import argparse
import csv
from collections import Counter, defaultdict
from datetime import date, datetime
import hashlib
import json
from pathlib import Path
from urllib.parse import urlparse

PRIMARY_REASON_ORDER = (
    "missing_or_invalid_result_publication_timestamp",
    "missing_or_invalid_kickoff_timestamp",
    "date_only_no_kickoff_order",
    "unapproved_row_level_training_licence",
    "incomplete_or_invalid_source_attribution",
    "cross_season_fixture_date_collision",
    "duplicate_fixture_identity",
    "duplicate_match_id",
    "invalid_score",
)
PUBLICATION_FIELDS = (
    "result_published_at_utc",
    "result_available_at_utc",
    "published_at_utc",
    "result_publication_time_utc",
)
REQUIRED_IDENTITY_FIELDS = (
    "match_id", "competition_id", "season", "home_team", "away_team",
)


def _normalise(value: str) -> str:
    return " ".join((value or "").strip().casefold().split())


def _timestamp(value: str) -> bool:
    if not value or not value.strip():
        return False
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return False
    return parsed.tzinfo is not None and parsed.utcoffset() is not None


def _nonnegative_integer(value: str) -> bool:
    try:
        return int(value) >= 0
    except (TypeError, ValueError):
        return False


def _fixture_key(row: dict[str, str]) -> tuple[str, str, str, str, str]:
    """Identify a fixture within its competition season, not across seasons."""
    return (
        _normalise(row.get("competition_id", "")),
        _normalise(row.get("season", "")),
        (row.get("match_date") or "").strip(),
        _normalise(row.get("home_team", "")),
        _normalise(row.get("away_team", "")),
    )


def _cross_season_date_key(row: dict[str, str]) -> tuple[str, str, str, str]:
    """Find suspicious same-date/team collisions whose season labels differ."""
    return (
        _normalise(row.get("competition_id", "")),
        (row.get("match_date") or "").strip(),
        _normalise(row.get("home_team", "")),
        _normalise(row.get("away_team", "")),
    )


def build_report(
    csv_path: Path,
    *,
    expected_canonical_sha256: str,
    source_manifest_path: Path,
    expected_source_release_sha256: str,
    approved_training_licences: list[str],
) -> dict:
    actual_digest = hashlib.sha256(csv_path.read_bytes()).hexdigest()
    if actual_digest != expected_canonical_sha256.lower():
        raise ValueError("canonical snapshot SHA-256 does not match the pinned digest")
    source_manifest = json.loads(source_manifest_path.read_text(encoding="utf-8"))
    archive_digest = (source_manifest.get("archive_sha256") or "").lower()
    if archive_digest != expected_source_release_sha256.lower():
        raise ValueError("source archive SHA-256 does not match the pinned release digest")

    with csv_path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames is None:
            raise ValueError("canonical snapshot has no CSV header")
        fields = list(reader.fieldnames)
        rows = list(reader)

    approved = {_normalise(x) for x in approved_training_licences}
    publication_field = next((name for name in PUBLICATION_FIELDS if name in fields), None)
    publication_column_present = publication_field is not None
    team_id_fields_present = "home_team_id" in fields and "away_team_id" in fields

    id_counts = Counter((row.get("match_id") or "").strip() for row in rows)
    fixture_groups: dict[tuple[str, str, str, str, str], list[int]] = defaultdict(list)
    cross_season_groups: dict[tuple[str, str, str, str], list[int]] = defaultdict(list)
    date_groups: dict[str, list[int]] = defaultdict(list)
    for index, row in enumerate(rows):
        fixture_groups[_fixture_key(row)].append(index)
        cross_season_groups[_cross_season_date_key(row)].append(index)
        match_date = (row.get("match_date") or "").strip()
        if match_date:
            date_groups[match_date].append(index)

    duplicate_fixture_indices = {
        index for group in fixture_groups.values() if len(group) > 1 for index in group
    }
    cross_season_collision_groups = {
        key: indices for key, indices in cross_season_groups.items()
        if len({(rows[i].get("season") or "").strip() for i in indices}) > 1
    }
    cross_season_collision_indices = {
        index for indices in cross_season_collision_groups.values() for index in indices
    }
    duplicate_id_indices = {
        index for index, row in enumerate(rows)
        if (row.get("match_id") or "").strip()
        and id_counts[(row.get("match_id") or "").strip()] > 1
    }

    reasons_by_row: list[list[str]] = []
    primary_reasons: Counter[str] = Counter()
    reason_counts: Counter[str] = Counter()
    eligible = 0
    date_only_count = 0
    round_missing = 0
    valid_dates = []
    season_counts: dict[tuple[str, str], dict[str, int]] = defaultdict(
        lambda: {"records": 0, "strict_eligible_records": 0}
    )
    competition_counts: Counter[str] = Counter()

    for index, row in enumerate(rows):
        reasons: list[str] = []
        for field in REQUIRED_IDENTITY_FIELDS:
            if not (row.get(field) or "").strip():
                reasons.append("missing_" + field)
        home = _normalise(row.get("home_team", ""))
        away = _normalise(row.get("away_team", ""))
        if home and away and home == away:
            reasons.append("identical_home_away_teams")

        precision = (row.get("date_precision") or "").strip().casefold()
        if precision == "date":
            date_only_count += 1
            reasons.append("date_only_no_kickoff_order")
        kickoff = (row.get("kickoff_utc") or "").strip()
        if not _timestamp(kickoff):
            reasons.append("missing_or_invalid_kickoff_timestamp")

        publication_value = (
            (row.get(publication_field) or "").strip() if publication_field else ""
        )
        if not _timestamp(publication_value):
            reasons.append("missing_or_invalid_result_publication_timestamp")

        if not _nonnegative_integer(row.get("home_goals", "")) or not _nonnegative_integer(row.get("away_goals", "")):
            reasons.append("invalid_score")

        licence = _normalise(row.get("upstream_licence", ""))
        if not licence or licence not in approved:
            reasons.append("unapproved_row_level_training_licence")

        source_url = (row.get("upstream_source_url") or "").strip()
        parsed_url = urlparse(source_url)
        if (
            not (row.get("upstream_source") or "").strip()
            or parsed_url.scheme != "https"
            or not parsed_url.netloc
        ):
            reasons.append("incomplete_or_invalid_source_attribution")

        if index in cross_season_collision_indices:
            reasons.append("cross_season_fixture_date_collision")
        if index in duplicate_id_indices:
            reasons.append("duplicate_match_id")
        if index in duplicate_fixture_indices:
            reasons.append("duplicate_fixture_identity")

        reasons = sorted(set(reasons))
        reasons_by_row.append(reasons)
        reason_counts.update(reasons)
        if reasons:
            primary = next((reason for reason in PRIMARY_REASON_ORDER if reason in reasons), reasons[0])
            primary_reasons[primary] += 1
        else:
            eligible += 1

        competition = (row.get("competition_id") or "").strip()
        season = (row.get("season") or "").strip()
        competition_counts[competition] += 1
        season_counts[(competition, season)]["records"] += 1
        if not reasons:
            season_counts[(competition, season)]["strict_eligible_records"] += 1

        raw_date = (row.get("match_date") or "").strip()
        try:
            valid_dates.append(date.fromisoformat(raw_date).isoformat())
        except ValueError:
            pass
        if not (row.get("round") or "").strip():
            round_missing += 1

    conflict_groups = []
    for key, indices in fixture_groups.items():
        if len(indices) > 1:
            scores = {
                (rows[i].get("home_goals"), rows[i].get("away_goals"))
                for i in indices
            }
            if len(scores) > 1:
                conflict_groups.append({
                    "competition_id": rows[indices[0]].get("competition_id", ""),
                    "season": rows[indices[0]].get("season", ""),
                    "match_date": rows[indices[0]].get("match_date", ""),
                    "match_ids": sorted((rows[i].get("match_id") or "") for i in indices),
                    "distinct_scorelines": [list(x) for x in sorted(scores)],
                })

    cross_season_collision_report = []
    for key, indices in cross_season_collision_groups.items():
        cross_season_collision_report.append({
            "competition_id": rows[indices[0]].get("competition_id", ""),
            "match_date": rows[indices[0]].get("match_date", ""),
            "home_team": rows[indices[0]].get("home_team", ""),
            "away_team": rows[indices[0]].get("away_team", ""),
            "seasons": sorted({(rows[i].get("season") or "").strip() for i in indices}),
            "match_ids": sorted((rows[i].get("match_id") or "") for i in indices),
            "scorelines": sorted({
                (rows[i].get("home_goals"), rows[i].get("away_goals")) for i in indices
            }),
        })

    ambiguous_date_rows = {
        index for indices in date_groups.values() if len(indices) > 1 for index in indices
    }
    season_report = [
        {
            "competition_id": competition,
            "season": season,
            **counts,
        }
        for (competition, season), counts in sorted(season_counts.items())
    ]
    return {
        "analysis_schema": "model-12-wfd-data-readiness-v2",
        "source": {
            "canonical_snapshot_sha256": actual_digest,
            "source_archive_sha256": archive_digest,
            "source_dataset_version": source_manifest.get("dataset_version"),
            "source_revision": source_manifest.get("revision"),
            "row_count": len(rows),
        },
        "strict_eligibility_policy": {
            "required_result_publication_timestamp": True,
            "required_timezone_aware_kickoff_timestamp": True,
            "required_approved_row_level_training_licence": True,
            "required_valid_score_and_fixture_identity": True,
            "required_complete_https_source_attribution": True,
            "duplicate_match_ids_or_fixture_identities_excluded": True,
            "cross_season_same_date_team_collisions_excluded_pending_review": True,
            "retrieved_at_utc_is_not_a_substitute_for_result_publication_time": True,
            "criteria_note": (
                "Publication availability must be independently evidenced. "
                "A date-only result or retrieval timestamp cannot establish when "
                "the result became knowable to a historical forecaster."
            ),
        },
        "schema_readiness": {
            "columns": fields,
            "result_publication_timestamp_column_present": publication_column_present,
            "result_publication_timestamp_column_used": publication_field,
            "home_team_id_and_away_team_id_present": team_id_fields_present,
            "retrieved_at_utc_present_but_not_publication_evidence": "retrieved_at_utc" in fields,
            "expected_fixture_inventory_available": False,
            "expected_fixture_inventory_note": (
                "Coverage completeness cannot be inferred from supplied rows alone."
            ),
        },
        "coverage": {
            "record_count": len(rows),
            "competition_count": len(competition_counts),
            "competition_season_count": len(season_counts),
            "distinct_team_labels": len({
                _normalise(row.get("home_team", "")) for row in rows
            } | {
                _normalise(row.get("away_team", "")) for row in rows
            }),
            "earliest_match_date": min(valid_dates) if valid_dates else None,
            "latest_match_date": max(valid_dates) if valid_dates else None,
            "date_only_records": date_only_count,
            "records_missing_round_label": round_missing,
            "records_on_dates_with_multiple_fixtures": len(ambiguous_date_rows),
            "ambiguous_match_date_group_count": sum(len(v) > 1 for v in date_groups.values()),
            "records_by_competition": dict(sorted(competition_counts.items())),
        },
        "integrity": {
            "duplicate_match_id_records": len(duplicate_id_indices),
            "duplicate_fixture_identity_records": len(duplicate_fixture_indices),
            "conflicting_duplicate_fixture_groups": conflict_groups,
            "cross_season_fixture_date_collision_records": len(cross_season_collision_indices),
            "cross_season_fixture_date_collision_groups": cross_season_collision_report,
            "invalid_score_records": reason_counts["invalid_score"],
        },
        "eligibility": {
            "strict_eligible_records": eligible,
            "strict_ineligible_records": len(rows) - eligible,
            "reason_counts_overlapping": dict(sorted(reason_counts.items())),
            "primary_exclusion_reason_counts": dict(sorted(primary_reasons.items())),
            "example_ineligible_match_ids": [
                (rows[i].get("match_id") or "")
                for i, reasons in enumerate(reasons_by_row)
                if reasons
            ][:20],
        },
        "competition_season_readiness": season_report,
        "scientific_status": {
            "strict_wfd_benchmark_eligible_records": eligible,
            "chronological_validation_performed": False,
            "predictive_accuracy_established": False,
            "forecasting_authorized": False,
            "production_authorized": False,
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True, type=Path)
    parser.add_argument("--source-manifest", required=True, type=Path)
    parser.add_argument("--expected-canonical-sha256", required=True)
    parser.add_argument("--expected-source-release-sha256", required=True)
    parser.add_argument("--approved-training-license", action="append", default=[])
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    report = build_report(
        args.input,
        expected_canonical_sha256=args.expected_canonical_sha256,
        source_manifest_path=args.source_manifest,
        expected_source_release_sha256=args.expected_source_release_sha256,
        approved_training_licences=args.approved_training_license,
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({
        "output": str(args.output),
        "records": report["coverage"]["record_count"],
        "strict_eligible_records": report["eligibility"]["strict_eligible_records"],
    }, indent=2))


if __name__ == "__main__":
    main()

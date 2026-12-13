"""Transparent quality diagnostics for canonical historical match datasets."""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Iterable

from omegaplus_engine.data.competition_identity import CompetitionIdentityCrosswalk
from omegaplus_engine.data.schema_v2 import CanonicalMatchV2, read_v2_snapshot
from omegaplus_engine.data.team_identity import TeamIdentityCrosswalk


@dataclass(frozen=True, slots=True)
class DatasetQualityReport:
    record_count: int
    duplicate_match_id_excess_count: int
    duplicate_fixture_identity_excess_count: int
    unresolved_team_identity_count: int
    unresolved_competition_identity_count: int
    date_only_record_count: int
    timestamp_precision_record_count: int
    upstream_source_counts: dict[str, int]
    upstream_licence_counts: dict[str, int]
    source_counts: dict[str, int]
    limitations: tuple[str, ...]


def audit_historical_dataset(
    records: Iterable[CanonicalMatchV2],
    *,
    provider: str,
    team_crosswalk: TeamIdentityCrosswalk,
    competition_crosswalk: CompetitionIdentityCrosswalk,
) -> DatasetQualityReport:
    """Count observable defects; deliberately avoids a misleading single score."""
    rows = tuple(records)
    match_ids = [row.match_id for row in rows]
    duplicate_ids = len(match_ids) - len(set(match_ids))
    fixture_keys: list[tuple[str, str, str, str, str] | None] = []
    unresolved_teams = 0
    unresolved_competitions = 0

    for row in rows:
        home = team_crosswalk.resolve(provider, row.home_team)
        away = team_crosswalk.resolve(provider, row.away_team)
        competition = competition_crosswalk.resolve(
            provider, row.competition_name, row.country
        )
        if (home.status != "matched" or away.status != "matched"
                or home.canonical_team_id == away.canonical_team_id):
            unresolved_teams += 1
        if competition.status != "matched":
            unresolved_competitions += 1
        if (home.status == "matched" and away.status == "matched"
                and home.canonical_team_id != away.canonical_team_id
                and competition.status == "matched"):
            fixture_keys.append((
                competition.canonical_competition_id or "",
                row.season, row.match_date.isoformat(),
                home.canonical_team_id or "", away.canonical_team_id or "",
            ))
        else:
            fixture_keys.append(None)

    valid_keys = [key for key in fixture_keys if key is not None]
    duplicate_fixtures = len(valid_keys) - len(set(valid_keys))
    return DatasetQualityReport(
        record_count=len(rows),
        duplicate_match_id_excess_count=duplicate_ids,
        duplicate_fixture_identity_excess_count=duplicate_fixtures,
        unresolved_team_identity_count=unresolved_teams,
        unresolved_competition_identity_count=unresolved_competitions,
        date_only_record_count=sum(row.date_precision == "date" for row in rows),
        timestamp_precision_record_count=sum(row.date_precision == "timestamp" for row in rows),
        upstream_source_counts=dict(sorted(Counter(row.upstream_source for row in rows).items())),
        upstream_licence_counts=dict(sorted(Counter(row.upstream_licence for row in rows).items())),
        source_counts=dict(sorted(Counter(row.source for row in rows).items())),
        limitations=(
            "Identity diagnostics are only as complete as the supplied reviewed crosswalks.",
            "Duplicate fixture identity counts exclude rows with unresolved team or competition identities.",
            "This audit does not verify source authenticity, licence terms, score correctness, or publication timestamps.",
            "No composite quality score is calculated; inspect each count and source distribution.",
        ),
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="omegaplus-audit-dataset-quality",
        description="Audit canonical historical match data using explicit identity crosswalks.",
    )
    parser.add_argument("--matches", required=True, help="Canonical match v2 CSV")
    parser.add_argument("--provider", required=True, help="Provider key used in both crosswalks")
    parser.add_argument("--team-crosswalk", required=True, help="Reviewed team alias CSV")
    parser.add_argument("--competition-crosswalk", required=True, help="Reviewed competition alias CSV")
    parser.add_argument("--output", required=True, help="JSON report destination")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        from omegaplus_engine.data.competition_identity import CompetitionIdentityCrosswalk
        from omegaplus_engine.data.team_identity import TeamIdentityCrosswalk
        records = read_v2_snapshot(args.matches, allow_duplicate_match_ids=True)
        report = audit_historical_dataset(
            records,
            provider=args.provider,
            team_crosswalk=TeamIdentityCrosswalk.from_csv(args.team_crosswalk),
            competition_crosswalk=CompetitionIdentityCrosswalk.from_csv(args.competition_crosswalk),
        )
        destination = Path(args.output)
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(
            json.dumps(asdict(report), indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
    except (OSError, ValueError) as exc:
        print(f"Dataset quality audit failed: {exc}", file=sys.stderr)
        return 2
    print(f"Audited {report.record_count} records.")
    print(f"Duplicate IDs: {report.duplicate_match_id_excess_count}")
    print(f"Duplicate fixture identities: {report.duplicate_fixture_identity_excess_count}")
    print(f"Unresolved teams: {report.unresolved_team_identity_count}")
    print(f"Unresolved competitions: {report.unresolved_competition_identity_count}")
    print(f"Report: {destination}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

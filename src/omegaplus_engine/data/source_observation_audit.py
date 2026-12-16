"""Audit observed match rows from a parsed source batch without inferring coverage.

The report is descriptive: it does not certify a season as complete, resolve
team aliases, assign timezones, or approve rows for model training.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import date
import hashlib
import json
from pathlib import Path


def _normalise(value: object) -> str:
    return " ".join(str(value or "").casefold().split())


def audit_source_observations(input_path: str | Path, output_path: str | Path | None = None) -> dict[str, object]:
    source = Path(input_path)
    raw = source.read_bytes()
    rows: list[dict[str, object]] = []
    malformed: list[dict[str, object]] = []
    for line_number, line in enumerate(raw.decode("utf-8-sig").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            item = json.loads(line)
            if not isinstance(item, dict):
                raise ValueError("JSONL record must be an object")
            rows.append(item)
        except (json.JSONDecodeError, ValueError) as exc:
            malformed.append({"line": line_number, "error": str(exc)})

    by_competition: Counter[str] = Counter()
    by_source_file: Counter[str] = Counter()
    by_month: Counter[str] = Counter()
    by_precision: Counter[str] = Counter()
    by_explicit_season: Counter[tuple[str, str]] = Counter()
    by_source_competition: Counter[tuple[str, str]] = Counter()
    competition_months: dict[str, set[str]] = defaultdict(set)
    competition_sources: dict[str, set[str]] = defaultdict(set)
    competition_dates: dict[str, list[date]] = defaultdict(list)
    rows_without_explicit_season = 0
    missing: Counter[str] = Counter()
    date_values: list[date] = []
    ids: set[str] = set()
    duplicate_ids: set[str] = set()
    fixture_groups: dict[tuple[str, str, str, str], list[dict[str, object]]] = defaultdict(list)
    invalid_scores = 0

    for row in rows:
        for field in ("match_id", "competition", "source_path", "source_id", "kickoff_local", "home_team", "away_team"):
            if not str(row.get(field) or "").strip():
                missing[field] += 1
        competition = str(row.get("competition") or "").strip()
        source_path = str(row.get("source_path") or "").strip()
        source_id = str(row.get("source_id") or "").strip()
        if competition:
            by_competition[competition] += 1
            if source_id:
                by_source_competition[(source_id, competition)] += 1
            season_value = str(row.get("season") or "").strip()
            if season_value:
                by_explicit_season[(competition, season_value)] += 1
            else:
                rows_without_explicit_season += 1
            if source_path:
                competition_sources[competition].add(source_path)
        if source_path:
            by_source_file[source_path] += 1
        precision = str(row.get("kickoff_time_precision") or "missing")
        by_precision[precision] += 1
        local = str(row.get("kickoff_local") or "")
        valid_date = False
        try:
            parsed = date.fromisoformat(local[:10])
            date_values.append(parsed)
            month = parsed.strftime("%Y-%m")
            by_month[month] += 1
            if competition:
                competition_months[competition].add(month)
                competition_dates[competition].append(parsed)
            valid_date = True
        except ValueError:
            missing["valid_calendar_date"] += 1
        hg, ag = row.get("home_goals"), row.get("away_goals")
        score_ok = all(isinstance(v, int) and not isinstance(v, bool) and v >= 0 for v in (hg, ag))
        if not score_ok:
            invalid_scores += 1
        match_id = str(row.get("match_id") or "").strip()
        if match_id:
            if match_id in ids:
                duplicate_ids.add(match_id)
            ids.add(match_id)
        home, away = str(row.get("home_team") or "").strip(), str(row.get("away_team") or "").strip()
        if valid_date and competition and home and away:
            key = (local[:10], _normalise(competition), _normalise(home), _normalise(away))
            fixture_groups[key].append({
                "match_id": match_id,
                "score": f"{hg}-{ag}" if score_ok else "invalid",
                "source_path": source_path,
            })

    duplicates = []
    for key, occurrences in sorted(fixture_groups.items()):
        if len(occurrences) > 1:
            duplicates.append({
                "fixture_key": list(key),
                "occurrences": occurrences,
                "score_conflict": len({item["score"] for item in occurrences}) > 1,
            })

    report: dict[str, object] = {
        "report_version": "source_observation_audit_v1",
        "input_file": source.name,
        "input_sha256": hashlib.sha256(raw).hexdigest(),
        "rows_read": len(rows),
        "malformed_json_lines": malformed,
        "competition_match_counts": dict(sorted(by_competition.items())),
        "source_competition_match_counts": [
            {"source_id": source_id, "competition_label": label, "observed_match_rows": count}
            for (source_id, label), count in sorted(by_source_competition.items())
        ],
        "competition_observed_coverage": {
            name: {
                "observed_match_rows": count,
                "source_file_count": len(competition_sources[name]),
                "observed_month_count": len(competition_months[name]),
                "first_observed_date": min(competition_dates[name]).isoformat() if competition_dates[name] else None,
                "last_observed_date": max(competition_dates[name]).isoformat() if competition_dates[name] else None,
                "season_completeness": "not_assessed",
            }
            for name, count in sorted(by_competition.items())
        },
        "explicit_season_match_counts": {
            f"{competition} :: {season}": count
            for (competition, season), count in sorted(by_explicit_season.items())
        },
        "rows_without_explicit_season": rows_without_explicit_season,
        "season_coverage_status": "explicit season fields only; no season inferred from dates or competition labels",
        "source_file_match_counts": dict(sorted(by_source_file.items())),
        "year_month_match_counts": dict(sorted(by_month.items())),
        "kickoff_time_precision_counts": dict(sorted(by_precision.items())),
        "date_range": {
            "first": min(date_values).isoformat() if date_values else None,
            "last": max(date_values).isoformat() if date_values else None,
        },
        "missing_or_invalid_field_counts": dict(sorted(missing.items())),
        "invalid_score_rows": invalid_scores,
        "duplicate_match_ids": sorted(duplicate_ids),
        "duplicate_fixtures": duplicates,
        "coverage_limitations": [
            "observed rows do not prove complete competition or season coverage",
            "season labels are not inferred from calendar years",
            "source-local kickoff timezones are unknown and remain unconverted",
            "team aliases and competition identities are not resolved",
        ],
        "training_eligibility": "not_approved",
    }
    if output_path is not None:
        destination = Path(output_path)
        destination.parent.mkdir(parents=True, exist_ok=True)
        with destination.open("x", encoding="utf-8") as handle:
            json.dump(report, handle, indent=2, ensure_ascii=False, sort_keys=True)
            handle.write("\n")
    return report

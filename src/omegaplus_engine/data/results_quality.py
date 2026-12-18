"""Read-only quality audit for persisted completed-match observations."""
from __future__ import annotations

from datetime import datetime, timezone


def _canonical_kickoff(value: object) -> str:
    """Normalize valid timestamps; retain invalid values for audit reporting."""
    raw = str(value)
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            return "invalid:" + raw
        return parsed.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    except (TypeError, ValueError):
        return "invalid:" + raw


def audit_result_observations(
    observations: list[dict[str, object]],
) -> dict[str, object]:
    findings: list[dict[str, object]] = []
    by_match: dict[str, list[dict[str, object]]] = {}
    required = (
        "match_id", "kickoff_utc", "competition", "home_team", "away_team",
        "home_goals", "away_goals", "source", "retrieved_at_utc",
        "observation_fingerprint",
    )
    for index, row in enumerate(observations):
        missing = [key for key in required if row.get(key) is None or row.get(key) == ""]
        if missing:
            findings.append({
                "code": "missing_required_fields",
                "observation_index": index,
                "fields": missing,
            })
            continue
        text_fields = (
            "match_id", "competition", "home_team", "away_team", "source",
            "observation_fingerprint",
        )
        invalid_text = [
            key for key in text_fields
            if not isinstance(row.get(key), str) or not row[key].strip()
        ]
        if invalid_text:
            findings.append({
                "code": "invalid_identity_fields",
                "observation_index": index,
                "fields": invalid_text,
            })
            # Do not let malformed identities participate in conflict grouping.
            continue
        try:
            kickoff = datetime.fromisoformat(str(row["kickoff_utc"]).replace("Z", "+00:00"))
            retrieved = datetime.fromisoformat(str(row["retrieved_at_utc"]).replace("Z", "+00:00"))
            if kickoff.tzinfo is None or kickoff.utcoffset() is None:
                raise ValueError("kickoff timezone missing")
            if retrieved.tzinfo is None or retrieved.utcoffset() is None:
                raise ValueError("retrieval timezone missing")
            if retrieved < kickoff:
                findings.append({
                    "code": "retrieved_before_kickoff",
                    "observation_index": index,
                })
        except (TypeError, ValueError):
            findings.append({
                "code": "invalid_or_naive_timestamp",
                "observation_index": index,
            })
        for field in ("home_goals", "away_goals"):
            value = row[field]
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                findings.append({
                    "code": "invalid_goal_value",
                    "observation_index": index,
                    "field": field,
                })
        by_match.setdefault(str(row["match_id"]), []).append(row)

    for match_id, rows in by_match.items():
        score_pairs = {(row.get("home_goals"), row.get("away_goals")) for row in rows}
        if len(score_pairs) > 1:
            findings.append({
                "code": "conflicting_result_observations",
                "match_id": match_id,
                "observation_count": len(rows),
                "distinct_score_count": len(score_pairs),
            })
        identities = {
            (
                " ".join(str(row.get("competition", "")).casefold().split()),
                _canonical_kickoff(row.get("kickoff_utc", "")),
                " ".join(str(row.get("home_team", "")).casefold().split()),
                " ".join(str(row.get("away_team", "")).casefold().split()),
            )
            for row in rows
        }
        if len(identities) > 1:
            findings.append({
                "code": "conflicting_match_identity",
                "match_id": match_id,
                "observation_count": len(rows),
                "distinct_identity_count": len(identities),
            })

    by_fixture: dict[tuple[str, str, str, str], list[dict[str, object]]] = {}
    fixture_identity_fields = ("match_id", "competition", "home_team", "away_team", "source")
    for row in observations:
        # Rows rejected above must not re-enter cross-provider grouping here.
        if any(
            not isinstance(row.get(field), str) or not row[field].strip()
            for field in fixture_identity_fields
        ):
            continue
        identity = (
            " ".join(str(row.get("competition", "")).casefold().split()),
            _canonical_kickoff(row.get("kickoff_utc", "")),
            " ".join(str(row.get("home_team", "")).casefold().split()),
            " ".join(str(row.get("away_team", "")).casefold().split()),
        )
        by_fixture.setdefault(identity, []).append(row)
    for identity, rows in by_fixture.items():
        match_ids = {str(row.get("match_id", "")) for row in rows}
        score_pairs = {(row.get("home_goals"), row.get("away_goals")) for row in rows}
        if len(match_ids) > 1 and len(score_pairs) > 1:
            findings.append({
                "code": "cross_provider_fixture_score_conflict",
                "fixture_identity": identity,
                "match_ids": sorted(match_ids),
                "distinct_score_count": len(score_pairs),
            })

    codes = sorted({item["code"] for item in findings})
    return {
        "status": "clean" if not findings else "findings",
        "observation_count": len(observations),
        "finding_count": len(findings),
        "finding_codes": codes,
        "findings": findings,
        "mutations_performed": 0,
    }

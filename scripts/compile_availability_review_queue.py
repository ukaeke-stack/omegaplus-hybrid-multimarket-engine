#!/usr/bin/env python3
"""Compile human-reviewed Wayback candidates into typed availability evidence."""
from __future__ import annotations

import argparse
import csv
import json
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

from omegaplus_engine.data.availability_evidence import AvailabilityEvidence

REQUIRED_FIELDS = {
    "match_id", "kickoff_utc", "home_team", "away_team", "expected_score",
    "official_result_url", "retrieved_at_utc", "evidence_class",
    "availability_bound_at_utc", "snapshot_url", "capture_timestamp",
    "cdx_digest", "content_sha256", "content_bytes", "result_context",
    "parser_version", "review_status", "reviewer_id", "reviewed_at_utc",
    "review_note",
}


def aware_utc(value: str, field: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (AttributeError, ValueError) as exc:
        raise ValueError(f"{field} must be an ISO-8601 timestamp") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{field} must include a timezone")
    return parsed.astimezone(timezone.utc)


def compile_review_queue(queue_path: Path, output_path: Path) -> dict:
    with queue_path.open(newline="", encoding="utf-8-sig") as stream:
        reader = csv.DictReader(stream)
        if reader.fieldnames is None or len(reader.fieldnames) != len(set(reader.fieldnames)):
            raise ValueError("Review queue must have unique CSV headers")
        missing = sorted(REQUIRED_FIELDS - set(reader.fieldnames))
        if missing:
            raise ValueError(f"Review queue missing required columns: {missing}")
        rows = list(reader)

    seen: set[str] = set()
    compiled = []
    counts = {"pending": 0, "no_candidate": 0, "rejected": 0, "verified": 0}
    for line_number, row in enumerate(rows, start=2):
        match_id = (row.get("match_id") or "").strip()
        if not match_id:
            raise ValueError(f"Review queue row {line_number} has no match_id")
        if match_id in seen:
            raise ValueError(f"Review queue contains duplicate match_id {match_id!r}")
        seen.add(match_id)
        status = (row.get("review_status") or "").strip()
        if status not in counts:
            raise ValueError(f"Review queue row {line_number} has unsupported review_status")
        counts[status] += 1
        if status in {"pending", "no_candidate"}:
            continue
        reviewed_at = (row.get("reviewed_at_utc") or "").strip()
        reviewer = (row.get("reviewer_id") or "").strip()
        note = (row.get("review_note") or "").strip()
        if not reviewed_at or not reviewer or not note:
            raise ValueError(f"Reviewed row {line_number} requires reviewer_id, reviewed_at_utc and review_note")
        reviewed_at_utc = aware_utc(reviewed_at, "reviewed_at_utc")
        if status == "rejected":
            continue
        if row["evidence_class"] != "ARCHIVE_CAPTURE_UPPER_BOUND":
            raise ValueError(f"Verified row {line_number} has unsupported evidence_class")
        official_url = urlparse(row["official_result_url"])
        if official_url.scheme != "https" or not official_url.netloc or official_url.username or official_url.password:
            raise ValueError(f"Verified row {line_number} has an invalid official result URL")
        if not row["cdx_digest"].strip() or not row["result_context"].strip():
            raise ValueError(f"Verified row {line_number} is missing CDX digest or reviewed result context")
        try:
            content_bytes = int(row["content_bytes"])
        except (TypeError, ValueError) as exc:
            raise ValueError(f"Verified row {line_number} has invalid content_bytes") from exc
        if content_bytes <= 0:
            raise ValueError(f"Verified row {line_number} content_bytes must be positive")
        retrieved_at = aware_utc(row["retrieved_at_utc"], "retrieved_at_utc")
        capture_at = aware_utc(row["availability_bound_at_utc"], "availability_bound_at_utc")
        kickoff_at = aware_utc(row["kickoff_utc"], "kickoff_utc")
        capture_token = capture_at.strftime("%Y%m%d%H%M%S")
        if capture_token != row["capture_timestamp"]:
            raise ValueError(f"Verified row {line_number} capture timestamp does not match its UTC bound")
        if capture_at < kickoff_at:
            raise ValueError(f"Verified row {line_number} archive capture predates kickoff")
        expected_snapshot = "https://web.archive.org/web/" + capture_token + "id_/" + row["official_result_url"]
        if row["snapshot_url"] != expected_snapshot:
            raise ValueError(f"Verified row {line_number} snapshot URL does not match its source and capture")
        evidence = AvailabilityEvidence(
            evidence_id=f"wayback:{match_id}:{capture_token}",
            match_id=match_id,
            subject="result",
            source_name="Internet Archive Wayback capture of official result page",
            source_url=row["official_result_url"],
            evidence_class="ARCHIVE_CAPTURE_UPPER_BOUND",
            retrieved_at_utc=retrieved_at,
            content_sha256=row["content_sha256"],
            parser_version=row["parser_version"],
            review_status="verified",
            archive_capture_at_utc=capture_at,
            reviewed_at_utc=reviewed_at_utc,
            reviewer_id=reviewer,
            observed_home_team=row["home_team"],
            observed_away_team=row["away_team"],
            observed_score=row["expected_score"],
        )
        compiled.append({
            "evidence": evidence.to_dict(),
            "archive_snapshot_url": row["snapshot_url"],
            "cdx_digest": row["cdx_digest"],
            "review_note": note,
        })

    output = {
        "schema_version": "1.0",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "source_queue": str(queue_path),
        "review_counts": counts,
        "compiled_verified_evidence_count": len(compiled),
        "strict_training_eligible_rows": 0,
        "evidence": compiled,
        "training_note": (
            "Verified capture evidence is a conservative availability upper bound only. "
            "Compilation does not independently establish feature lineage or training eligibility."
        ),
    }
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(output, indent=2) + "\n", encoding="utf-8")
    return output


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("review_queue", type=Path)
    parser.add_argument("--output", type=Path, default=Path("verified_availability_evidence.json"))
    args = parser.parse_args()
    result = compile_review_queue(args.review_queue, args.output)
    print(json.dumps({key: value for key, value in result.items() if key != "evidence"}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

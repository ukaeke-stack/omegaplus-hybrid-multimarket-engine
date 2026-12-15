"""Apply explicitly verified WFD corrections as a separate immutable research overlay.

The pinned source archive and canonical import are never rewritten. Every
correction must match the original value and carry an HTTPS evidence URL.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sys
from dataclasses import replace
from datetime import date
from pathlib import Path

from omegaplus_engine.data.schema_v2 import read_v2_snapshot, write_v2_snapshot
from omegaplus_engine.data.v2_quality import audit_v2_dataset

LEDGER_COLUMNS = (
    "match_id", "field", "original_value", "corrected_value", "reason",
    "evidence_url", "adjudication_status",
)


def apply_wfd_adjudications(
    input_path: str | Path,
    adjudications_path: str | Path,
    output_path: str | Path,
    *,
    require_no_score_conflicts: bool = False,
) -> dict[str, object]:
    source = Path(input_path)
    ledger_path = Path(adjudications_path)
    output = Path(output_path)
    manifest_path = output.with_suffix(output.suffix + ".manifest.json")
    if not source.is_file():
        raise FileNotFoundError(source)
    if not ledger_path.is_file():
        raise FileNotFoundError(ledger_path)
    for target in (output, manifest_path):
        if target.exists():
            raise FileExistsError(f"refusing to overwrite existing artifact: {target}")

    source_bytes = source.read_bytes()
    ledger_bytes = ledger_path.read_bytes()
    records = read_v2_snapshot(source)
    by_id = {record.match_id: index for index, record in enumerate(records)}
    if len(by_id) != len(records):
        raise ValueError("canonical input contains duplicate match IDs")

    with ledger_path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames is None or tuple(reader.fieldnames) != LEDGER_COLUMNS:
            raise ValueError("adjudication CSV header does not match the reviewed ledger schema")
        entries = list(reader)

    seen: set[str] = set()
    applied: list[dict[str, str]] = []
    for line, item in enumerate(entries, start=2):
        match_id = (item.get("match_id") or "").strip()
        if not match_id or match_id in seen:
            raise ValueError(f"line {line}: missing or duplicate adjudication match_id")
        seen.add(match_id)
        if item.get("field") != "match_date":
            raise ValueError(f"line {line}: only match_date adjudications are permitted")
        if item.get("adjudication_status") != "verified_overlay_pending":
            raise ValueError(f"line {line}: adjudication is not marked verified_overlay_pending")
        evidence_url = (item.get("evidence_url") or "").strip()
        if not evidence_url.startswith("https://"):
            raise ValueError(f"line {line}: evidence_url must use HTTPS")
        reason = (item.get("reason") or "").strip()
        if not reason:
            raise ValueError(f"line {line}: adjudication reason is required")
        if match_id not in by_id:
            raise ValueError(f"line {line}: match_id not found in canonical input: {match_id}")

        index = by_id[match_id]
        record = records[index]
        original = (item.get("original_value") or "").strip()
        corrected = (item.get("corrected_value") or "").strip()
        if record.date_precision != "date" or record.kickoff_utc is not None:
            raise ValueError(f"line {line}: date correction requires a date-precision source record")
        if record.match_date.isoformat() != original:
            raise ValueError(
                f"line {line}: original_value mismatch for {match_id}; "
                f"expected {record.match_date.isoformat()!r}"
            )
        try:
            corrected_date = date.fromisoformat(corrected)
        except ValueError as exc:
            raise ValueError(f"line {line}: corrected_value must be an ISO date") from exc
        if corrected_date == record.match_date:
            raise ValueError(f"line {line}: correction does not change the source date")

        records[index] = replace(record, match_date=corrected_date)
        applied.append({
            "match_id": match_id,
            "field": "match_date",
            "original_value": original,
            "corrected_value": corrected_date.isoformat(),
            "reason": reason,
            "evidence_url": evidence_url,
            "status": "applied_to_research_overlay",
        })

    if not applied:
        raise ValueError("adjudication ledger contains no corrections")

    quality = audit_v2_dataset(records).to_dict()
    if require_no_score_conflicts and quality["conflicting_fixture_groups"]:
        raise ValueError(
            "adjudicated research snapshot still contains score-conflicting fixture groups"
        )

    output.parent.mkdir(parents=True, exist_ok=True)
    try:
        write_v2_snapshot(records, output)
        manifest = {
            "manifest_version": 1,
            "dataset_version": "1.0.0",
            "source_id": "world_football_database_v1",
            "source_canonical_file": source.name,
            "source_canonical_sha256": hashlib.sha256(source_bytes).hexdigest(),
            "adjudications_file": ledger_path.name,
            "adjudications_sha256": hashlib.sha256(ledger_bytes).hexdigest(),
            "output_file": output.name,
            "output_sha256": hashlib.sha256(output.read_bytes()).hexdigest(),
            "record_count": len(records),
            "applied_adjudications": applied,
            "quality_report": quality,
            "training_eligibility": "not_approved",
            "forecast_authorization": "not_granted",
        }
        with manifest_path.open("x", encoding="utf-8") as handle:
            json.dump(manifest, handle, indent=2, sort_keys=True, ensure_ascii=False)
            handle.write("\n")
    except Exception:
        output.unlink(missing_ok=True)
        manifest_path.unlink(missing_ok=True)
        raise
    return manifest


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="omegaplus-adjudicate-wfd-v2",
        description="Apply a verified WFD date correction as a separate research snapshot.",
    )
    parser.add_argument("--input", required=True, help="Canonical v2 input CSV")
    parser.add_argument("--adjudications", required=True, help="Reviewed adjudication ledger CSV")
    parser.add_argument("--output", required=True, help="New corrected research snapshot CSV")
    parser.add_argument(
        "--require-no-score-conflicts",
        action="store_true",
        help="Fail closed if any conflicting fixture group remains after adjudication",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        result = apply_wfd_adjudications(
            args.input, args.adjudications, args.output,
            require_no_score_conflicts=args.require_no_score_conflicts,
        )
    except (OSError, ValueError) as exc:
        print(f"WFD adjudication failed: {exc}", file=sys.stderr)
        return 2
    print(json.dumps({
        "record_count": result["record_count"],
        "applied_adjudications": result["applied_adjudications"],
        "output_file": result["output_file"],
        "output_sha256": result["output_sha256"],
        "conflicting_fixture_groups": result["quality_report"]["conflicting_fixture_groups"],
        "training_eligibility": result["training_eligibility"],
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

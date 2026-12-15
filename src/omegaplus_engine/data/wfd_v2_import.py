"""Import a checksum-pinned WFD CSV release into canonical schema v2.

The importer preserves date precision and row-level upstream provenance. It
never assigns a timezone to date-only rows and does not authorize model use.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from omegaplus_engine.data.adapters_wfd import (
    WFD_DATASET_URL,
    WFD_DOI,
    WFD_LICENSE,
    WFD_DATASET_VERSION,
    WorldFootballDatabaseCsvAdapter,
)
from omegaplus_engine.data.schema_v2 import from_wfd_record, write_v2_snapshot
from omegaplus_engine.data.v2_quality import audit_v2_dataset

ALLOWED_UPSTREAM_LICENSES = {"CC0", "CC0-1.0", "CC0 1.0"}


def _parse_timestamp(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("retrieved-at must be an ISO-8601 timestamp with timezone")
    return parsed.astimezone(timezone.utc)


def import_wfd_v2(
    input_path: str | Path,
    output_path: str | Path,
    *,
    expected_sha256: str,
    retrieved_at_utc: datetime,
    confirmed_dataset_license: str,
) -> dict[str, object]:
    """Validate and import one WFD CSV snapshot without overwriting prior artifacts."""
    source = Path(input_path)
    output = Path(output_path)
    manifest_path = output.with_suffix(output.suffix + ".manifest.json")
    report_path = output.with_suffix(output.suffix + ".quality.json")
    quarantine_path = output.with_suffix(output.suffix + ".quarantine.jsonl")
    if not source.is_file():
        raise FileNotFoundError(source)
    if confirmed_dataset_license != WFD_LICENSE:
        raise ValueError(f"dataset licence confirmation must exactly equal {WFD_LICENSE!r}")
    if retrieved_at_utc.tzinfo is None or retrieved_at_utc.utcoffset() is None:
        raise ValueError("retrieved_at_utc must be timezone-aware")
    for destination in (output, manifest_path, report_path, quarantine_path):
        if destination.exists():
            raise FileExistsError(f"refusing to overwrite existing artifact: {destination}")

    adapter = WorldFootballDatabaseCsvAdapter(source, expected_sha256=expected_sha256)
    native_rows = adapter.fetch_matches(quarantine_invalid_dates=True)
    observed_licenses = [
        row.upstream_licence for row in native_rows
    ] + [
        (item.raw_row.get("upstream_licence") or "").strip()
        for item in adapter.quarantined_rows
    ]
    unapproved = sorted({
        licence for licence in observed_licenses
        if licence not in ALLOWED_UPSTREAM_LICENSES
    })
    if unapproved:
        raise ValueError(
            "WFD row contains an upstream licence outside the reviewed CC0 allowlist: "
            + ", ".join(unapproved)
        )

    records = [
        from_wfd_record(row, retrieved_at_utc=retrieved_at_utc)
        for row in native_rows
    ]
    report = audit_v2_dataset(records)
    metadata = adapter.release_metadata()
    source_sha = metadata["source_sha256"]
    payload: dict[str, object] = {
        "manifest_version": 1,
        "schema_version": "canonical-match-v2",
        "source_id": "world_football_database_v1",
        "dataset": metadata["dataset"],
        "dataset_version": WFD_DATASET_VERSION,
        "dataset_url": WFD_DATASET_URL,
        "dataset_doi": WFD_DOI,
        "dataset_license": WFD_LICENSE,
        "source_file": source.name,
        "source_sha256": source_sha,
        "retrieved_at_utc": retrieved_at_utc.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
        "record_count": len(records),
        "accepted_rows": len(records),
        "excluded_rows": len(adapter.quarantined_rows),
        "quarantined_rows": len(adapter.quarantined_rows),
        "quarantine_output": quarantine_path.name,
        "canonical_output": output.name if records else None,
        "canonical_sha256": None,
        "quality_report": report.to_dict(),
        "training_eligibility": "not_approved",
        "forecast_authorization": "not_granted",
    }

    output.parent.mkdir(parents=True, exist_ok=True)
    if records:
        write_v2_snapshot(records, output)
        payload["canonical_sha256"] = hashlib.sha256(output.read_bytes()).hexdigest()
    else:
        payload["canonical_sha256"] = None
    try:
        with quarantine_path.open("x", encoding="utf-8") as handle:
            for item in adapter.quarantined_rows:
                handle.write(json.dumps({
                    "source_row_number": item.source_row_number,
                    "reason": item.reason,
                    "raw_row": item.raw_row,
                }, sort_keys=True, ensure_ascii=False) + "\n")
        payload["quarantine_sha256"] = hashlib.sha256(quarantine_path.read_bytes()).hexdigest()
        with manifest_path.open("x", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2, sort_keys=True, ensure_ascii=False)
            handle.write("\n")
        with report_path.open("x", encoding="utf-8") as handle:
            json.dump(report.to_dict(), handle, indent=2, sort_keys=True, ensure_ascii=False)
            handle.write("\n")
    except Exception:
        output.unlink(missing_ok=True)
        manifest_path.unlink(missing_ok=True)
        report_path.unlink(missing_ok=True)
        quarantine_path.unlink(missing_ok=True)
        raise
    return payload


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="omegaplus-import-wfd-v2",
        description="Import a checksum-pinned WFD CSV into canonical v2.",
    )
    parser.add_argument("--input", required=True, help="Acquired WFD CSV file")
    parser.add_argument("--output", required=True, help="New canonical v2 CSV path")
    parser.add_argument("--expected-sha256", required=True, help="Independently recorded source SHA-256")
    parser.add_argument("--retrieved-at", required=True, help="ISO-8601 retrieval time including timezone")
    parser.add_argument("--confirm-dataset-license", required=True, help="Must be exactly 'CC BY 4.0'")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        result = import_wfd_v2(
            args.input,
            args.output,
            expected_sha256=args.expected_sha256,
            retrieved_at_utc=_parse_timestamp(args.retrieved_at),
            confirmed_dataset_license=args.confirm_dataset_license,
        )
    except (OSError, ValueError) as exc:
        print(f"WFD canonical v2 import failed: {exc}", file=sys.stderr)
        return 2
    print(json.dumps({
        "source_id": result["source_id"],
        "record_count": result["record_count"],
        "accepted_rows": result["accepted_rows"],
        "excluded_rows": result["excluded_rows"],
        "quarantine_output": result["quarantine_output"],
        "canonical_output": result["canonical_output"],
        "canonical_sha256": result["canonical_sha256"],
        "manifest": str(Path(args.output).with_suffix(Path(args.output).suffix + ".manifest.json")),
        "training_eligibility": "not_approved",
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

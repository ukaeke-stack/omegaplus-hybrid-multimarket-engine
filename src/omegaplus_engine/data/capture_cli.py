"""One-shot command for authorized live HTTPS provider capture."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sys

from omegaplus_engine.data.capture_orchestration import (
    CaptureOrchestrator,
    CaptureRequest,
    ProviderCaptureGrant,
)
from omegaplus_engine.data.http_capture import UrllibCaptureProvider
from omegaplus_engine.data.observation_ledger import ObservationLedger


def _timestamp(value: str, field: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except (AttributeError, ValueError) as exc:
        raise ValueError(f"{field} must be a valid ISO-8601 timestamp") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{field} must include a timezone")
    return parsed.astimezone(timezone.utc)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="omegaplus-capture",
        description="Capture one raw HTTPS provider response under an explicit rights grant.",
    )
    parser.add_argument("--provider", required=True)
    parser.add_argument("--endpoint", required=True, help="HTTPS endpoint; credentials in URL query parameters are rejected")
    parser.add_argument("--source-record-id", required=True)
    parser.add_argument("--purpose", required=True)
    parser.add_argument("--allowed-host", action="append", required=True, help="Approved hostname; repeat for multiple hosts")
    parser.add_argument("--approval-reference", required=True)
    parser.add_argument("--rights-review-reference", required=True)
    parser.add_argument("--valid-from-utc", required=True)
    parser.add_argument("--valid-until-utc", required=True)
    parser.add_argument("--kickoff-at-utc")
    parser.add_argument("--bearer-token-env", help="Environment variable containing the provider bearer token")
    parser.add_argument("--ledger", required=True, help="Persistent append-only observation SQLite database")
    parser.add_argument("--collector-version", default="omegaplus-http-capture-v1")
    parser.add_argument("--timeout-seconds", type=float, default=20.0)
    parser.add_argument("--max-response-bytes", type=int, default=5_000_000)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        grant = ProviderCaptureGrant(
            provider_name=args.provider,
            approval_reference=args.approval_reference,
            rights_review_reference=args.rights_review_reference,
            allowed_hosts=frozenset(args.allowed_host),
            permitted_purposes=frozenset({args.purpose}),
            valid_from_utc=_timestamp(args.valid_from_utc, "valid_from_utc"),
            valid_until_utc=_timestamp(args.valid_until_utc, "valid_until_utc"),
        )
        provider = UrllibCaptureProvider(
            args.provider,
            allowed_hosts=grant.allowed_hosts,
            bearer_token_env=args.bearer_token_env,
            timeout_seconds=args.timeout_seconds,
            max_response_bytes=args.max_response_bytes,
        )
        ledger_path = Path(args.ledger)
        ledger_path.parent.mkdir(parents=True, exist_ok=True)
        ledger = ObservationLedger(ledger_path)
        orchestrator = CaptureOrchestrator(
            ledger, collector_version=args.collector_version
        )
        orchestrator.register_provider(provider, grant)
        request = CaptureRequest(
            source_record_id=args.source_record_id,
            endpoint=args.endpoint,
            purpose=args.purpose,
            kickoff_at_utc=(
                _timestamp(args.kickoff_at_utc, "kickoff_at_utc")
                if args.kickoff_at_utc else None
            ),
        )
        receipt = orchestrator.capture(args.provider, request)
    except (OSError, ValueError, TypeError, RuntimeError, PermissionError) as exc:
        print(f"Capture failed: {exc}", file=sys.stderr)
        return 2
    print(json.dumps({
        "provider": receipt.provider_name,
        "observation_id": receipt.observation_id,
        "observed_at_utc": receipt.observed_at_utc.isoformat().replace("+00:00", "Z"),
        "payload_sha256": receipt.payload_sha256,
        "response_status": receipt.response_status,
        "ledger": str(ledger_path),
    }, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

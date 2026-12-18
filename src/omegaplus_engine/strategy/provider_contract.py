"""Strict provider readback and production control-plane contract validation.

These validators do not prove a live provider conforms. They validate returned
claims and required deployment configuration; provider conformance still
requires authenticated integration tests against the actual target.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import re
from typing import Mapping


_SHA256 = re.compile(r"^[0-9a-f]{64}$")


@dataclass(frozen=True)
class ProviderReadback:
    market_id: str
    release_id: str | None
    artifact_digest: str | None
    observed_at: datetime
    authenticated: bool
    consistency: str
    revision: str


def parse_provider_readback(
    value: object, *, expected_market_id: str, now: datetime | None = None,
    max_age: timedelta = timedelta(seconds=30),
    max_future_skew: timedelta = timedelta(seconds=5),
) -> ProviderReadback:
    """Parse and fail closed on incomplete, stale, unauthenticated readback."""
    if not isinstance(value, Mapping):
        raise ValueError("provider readback must be a mapping")
    required = {
        "market_id", "release_id", "artifact_digest", "observed_at",
        "authenticated", "consistency", "revision",
    }
    if not required.issubset(value):
        raise ValueError("provider readback is missing required fields")
    market_id, release_id = value["market_id"], value["release_id"]
    digest, timestamp = value["artifact_digest"], value["observed_at"]
    if not isinstance(market_id, str) or not market_id.strip():
        raise ValueError("provider market_id must be non-empty")
    if market_id != expected_market_id:
        raise ValueError("provider readback market mismatch")
    if (release_id is None) != (digest is None):
        raise ValueError("provider release_id and digest must both be null or both be set")
    if release_id is not None and (not isinstance(release_id, str) or not release_id.strip()):
        raise ValueError("provider release_id must be non-empty")
    if digest is not None and (not isinstance(digest, str) or not _SHA256.fullmatch(digest)):
        raise ValueError("provider artifact_digest must be lowercase SHA-256")
    if value["authenticated"] is not True:
        raise ValueError("provider readback is not authenticated")
    if value["consistency"] != "strong":
        raise ValueError("provider readback is not strongly consistent")
    if not isinstance(value["revision"], str) or not value["revision"].strip():
        raise ValueError("provider revision must be non-empty")
    if not isinstance(timestamp, str):
        raise ValueError("provider observed_at must be an ISO-8601 timestamp")
    try:
        observed = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("provider observed_at is invalid") from exc
    if observed.tzinfo is None or observed.utcoffset() is None:
        raise ValueError("provider observed_at must include a timezone")
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None or current.utcoffset() is None:
        raise ValueError("validation clock must be timezone-aware")
    age = current.astimezone(timezone.utc) - observed.astimezone(timezone.utc)
    if age > max_age:
        raise ValueError("provider readback is stale")
    if age < -max_future_skew:
        raise ValueError("provider readback timestamp is in the future")
    return ProviderReadback(
        market_id=market_id, release_id=release_id, artifact_digest=digest,
        observed_at=observed.astimezone(timezone.utc), authenticated=True,
        consistency="strong", revision=value["revision"],
    )


PRODUCTION_CONTROL_PLANE_REQUIREMENTS = (
    "durable_remote_journal",
    "asymmetric_signing",
    "managed_key_custody",
    "protected_immutable_artifact_store",
    "provider_target_identity",
    "authenticated_strong_readback",
    "atomic_digest_bound_cas",
    "provider_idempotency",
    "independent_monitoring",
    "tested_rollback",
    "multi_host_validation",
)


def validate_production_control_plane(config: Mapping[str, object]) -> tuple[str, ...]:
    """Return missing/false production prerequisites; never activates anything."""
    if not isinstance(config, Mapping):
        raise ValueError("production control-plane config must be a mapping")
    return tuple(
        key for key in PRODUCTION_CONTROL_PLANE_REQUIREMENTS
        if config.get(key) is not True
    )

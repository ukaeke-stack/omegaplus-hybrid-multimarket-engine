"""Signed supervisor evidence for fail-closed migration writer exclusion.

This module verifies assertions from a trusted deployment supervisor. It does
not discover or stop processes itself; production callers must obtain the
inventory and fence from an authoritative supervisor adapter.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import json
from typing import Iterable, Mapping


@dataclass(frozen=True, slots=True)
class WriterIdentity:
    instance_id: str
    worker_kind: str
    build_id: str
    host_id: str


@dataclass(frozen=True, slots=True)
class SupervisorAttestation:
    maintenance_token: str
    generation: int
    issued_at: str
    expires_at: str
    fence_held: bool
    writers: tuple[dict[str, str], ...]
    signature: str


def _utc(value: datetime) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("supervisor timestamps must be timezone-aware")
    return value.astimezone(timezone.utc)


def _canonical(payload: Mapping[str, object]) -> bytes:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()


def _payload(attestation: SupervisorAttestation) -> dict[str, object]:
    return {
        "maintenance_token": attestation.maintenance_token,
        "generation": attestation.generation,
        "issued_at": attestation.issued_at,
        "expires_at": attestation.expires_at,
        "fence_held": attestation.fence_held,
        "writers": list(attestation.writers),
    }


def sign_supervisor_attestation(
    *,
    maintenance_token: str,
    generation: int,
    issued_at: datetime,
    expires_at: datetime,
    fence_held: bool,
    writers: Iterable[WriterIdentity],
    signing_key: bytes,
) -> SupervisorAttestation:
    """Sign supervisor-observed inventory; intended for a trusted supervisor."""
    if not isinstance(signing_key, bytes) or len(signing_key) < 32:
        raise ValueError("supervisor signing key must contain at least 32 bytes")
    if not isinstance(maintenance_token, str) or not maintenance_token.strip():
        raise ValueError("maintenance token must be non-empty")
    if isinstance(generation, bool) or not isinstance(generation, int) or generation < 1:
        raise ValueError("maintenance generation must be a positive integer")
    issued, expires = _utc(issued_at), _utc(expires_at)
    if expires <= issued:
        raise ValueError("attestation expiry must follow issue time")
    if not isinstance(fence_held, bool) or not fence_held:
        raise ValueError("supervisor must hold the process-start/write fence")
    normalized: list[dict[str, str]] = []
    seen: set[str] = set()
    for writer in writers:
        if not isinstance(writer, WriterIdentity):
            raise ValueError("writer inventory contains an invalid identity")
        fields = (writer.instance_id, writer.worker_kind, writer.build_id, writer.host_id)
        if any(not isinstance(value, str) or not value.strip() for value in fields):
            raise ValueError("writer identity fields must be non-empty strings")
        if writer.instance_id in seen:
            raise ValueError("writer inventory contains duplicate instance IDs")
        seen.add(writer.instance_id)
        normalized.append({
            "instance_id": writer.instance_id,
            "worker_kind": writer.worker_kind,
            "build_id": writer.build_id,
            "host_id": writer.host_id,
            "state": "stopped",
        })
    normalized.sort(key=lambda item: item["instance_id"])
    provisional = SupervisorAttestation(
        maintenance_token.strip(), generation, issued.isoformat(), expires.isoformat(),
        True, tuple(normalized), "",
    )
    signature = hmac.new(signing_key, _canonical(_payload(provisional)), hashlib.sha256).hexdigest()
    return SupervisorAttestation(
        provisional.maintenance_token, provisional.generation, provisional.issued_at,
        provisional.expires_at, provisional.fence_held, provisional.writers, signature,
    )


def verify_supervisor_attestation(
    attestation: SupervisorAttestation,
    *,
    expected_writers: Iterable[WriterIdentity],
    maintenance_token: str,
    generation: int,
    now: datetime,
    signing_key: bytes,
    maximum_age_seconds: int = 60,
    clock_skew_seconds: int = 5,
) -> dict[str, object]:
    """Verify signed, fresh, exact inventory and held fence; fail closed."""
    if not isinstance(attestation, SupervisorAttestation):
        raise ValueError("supervisor attestation is missing or has an unsupported type")
    if not isinstance(signing_key, bytes) or len(signing_key) < 32:
        raise ValueError("supervisor signing key must contain at least 32 bytes")
    if (isinstance(maximum_age_seconds, bool) or not isinstance(maximum_age_seconds, int)
            or maximum_age_seconds < 1 or isinstance(clock_skew_seconds, bool)
            or not isinstance(clock_skew_seconds, int) or clock_skew_seconds < 0):
        raise ValueError("attestation age and clock-skew limits are invalid")
    if (not isinstance(generation, int) or isinstance(generation, bool) or generation < 1
            or not isinstance(maintenance_token, str) or not maintenance_token):
        raise ValueError("expected maintenance identity is invalid")

    expected: dict[str, tuple[str, str, str]] = {}
    for writer in expected_writers:
        if not isinstance(writer, WriterIdentity):
            raise ValueError("expected writer inventory contains an invalid identity")
        if writer.instance_id in expected:
            raise ValueError("expected writer inventory contains duplicate instance IDs")
        expected[writer.instance_id] = (writer.worker_kind, writer.build_id, writer.host_id)

    try:
        issued = datetime.fromisoformat(attestation.issued_at)
        expires = datetime.fromisoformat(attestation.expires_at)
        current = _utc(now)
        issued_utc, expires_utc = _utc(issued), _utc(expires)
    except (TypeError, ValueError) as exc:
        raise ValueError("attestation timestamps are invalid") from exc

    if attestation.maintenance_token != maintenance_token or attestation.generation != generation:
        raise ValueError("attestation belongs to a different maintenance generation")
    if attestation.fence_held is not True:
        raise ValueError("supervisor process-start/write fence is not held")
    if issued_utc > current + timedelta(seconds=clock_skew_seconds):
        raise ValueError("attestation issue time is in the future")
    if current >= expires_utc or expires_utc <= issued_utc:
        raise ValueError("attestation is expired or has an invalid lifetime")
    if current - issued_utc > timedelta(seconds=maximum_age_seconds):
        raise ValueError("attestation is stale")

    supplied_signature = attestation.signature
    if not isinstance(supplied_signature, str) or len(supplied_signature) != 64:
        raise ValueError("attestation signature is malformed")
    expected_signature = hmac.new(
        signing_key, _canonical(_payload(attestation)), hashlib.sha256
    ).hexdigest()
    if not hmac.compare_digest(supplied_signature, expected_signature):
        raise ValueError("attestation signature verification failed")

    observed: dict[str, tuple[str, str, str]] = {}
    for item in attestation.writers:
        if not isinstance(item, dict):
            raise ValueError("attested writer inventory is malformed")
        instance_id = item.get("instance_id")
        if not isinstance(instance_id, str) or not instance_id or instance_id in observed:
            raise ValueError("attested writer identity is missing or duplicated")
        if item.get("state") != "stopped":
            raise ValueError(f"writer {instance_id} is not confirmed stopped")
        values = (item.get("worker_kind"), item.get("build_id"), item.get("host_id"))
        if any(not isinstance(value, str) or not value for value in values):
            raise ValueError("attested writer metadata is incomplete")
        observed[instance_id] = values  # type: ignore[assignment]

    if observed != expected:
        missing = sorted(set(expected) - set(observed))
        unexpected = sorted(set(observed) - set(expected))
        mismatched = sorted(
            instance for instance in set(expected) & set(observed)
            if expected[instance] != observed[instance]
        )
        raise ValueError(
            f"writer inventory mismatch: missing={missing}, unexpected={unexpected}, "
            f"identity_mismatch={mismatched}"
        )
    return {
        "verified": True,
        "generation": generation,
        "writer_count": len(observed),
        "inventory_digest": hashlib.sha256(_canonical(_payload(attestation))).hexdigest(),
        "fence_held": True,
        "expires_at": expires_utc.isoformat(),
    }

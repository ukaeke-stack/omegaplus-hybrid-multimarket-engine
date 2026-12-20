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


_WRITER_KEYS = frozenset({
    "instance_id", "worker_kind", "build_id", "host_id", "state",
})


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


def _validate_identity(writer: WriterIdentity, *, label: str) -> tuple[str, str, str, str]:
    if not isinstance(writer, WriterIdentity):
        raise ValueError(f"{label} contains an invalid identity")
    fields = (writer.instance_id, writer.worker_kind, writer.build_id, writer.host_id)
    if any(not isinstance(value, str) or not value.strip() for value in fields):
        raise ValueError(f"{label} fields must be non-empty strings")
    return fields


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
        instance_id, worker_kind, build_id, host_id = _validate_identity(
            writer, label="writer inventory"
        )
        if instance_id in seen:
            raise ValueError("writer inventory contains duplicate instance IDs")
        seen.add(instance_id)
        normalized.append({
            "instance_id": instance_id,
            "worker_kind": worker_kind,
            "build_id": build_id,
            "host_id": host_id,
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
            or not isinstance(maintenance_token, str) or not maintenance_token.strip()):
        raise ValueError("expected maintenance identity is invalid")

    # Validate the signed envelope's shape before canonical serialization. This
    # prevents malformed dataclass instances from escaping as TypeError/JSON errors.
    if (not isinstance(attestation.maintenance_token, str)
            or not attestation.maintenance_token.strip()
            or isinstance(attestation.generation, bool)
            or not isinstance(attestation.generation, int)
            or attestation.generation < 1
            or not isinstance(attestation.issued_at, str)
            or not isinstance(attestation.expires_at, str)
            or not isinstance(attestation.fence_held, bool)
            or not isinstance(attestation.writers, tuple)
            or not isinstance(attestation.signature, str)):
        raise ValueError("attestation envelope is malformed")
    for item in attestation.writers:
        if (not isinstance(item, dict) or set(item) != _WRITER_KEYS
                or any(not isinstance(value, str) for value in item.values())):
            raise ValueError("attested writer inventory is malformed")

    expected: dict[str, tuple[str, str, str]] = {}
    for writer in expected_writers:
        instance_id, worker_kind, build_id, host_id = _validate_identity(
            writer, label="expected writer inventory"
        )
        if instance_id in expected:
            raise ValueError("expected writer inventory contains duplicate instance IDs")
        expected[instance_id] = (worker_kind, build_id, host_id)

    try:
        issued = datetime.fromisoformat(attestation.issued_at)
        expires = datetime.fromisoformat(attestation.expires_at)
        current = _utc(now)
        issued_utc, expires_utc = _utc(issued), _utc(expires)
    except (TypeError, ValueError) as exc:
        raise ValueError("attestation timestamps are invalid") from exc

    if (attestation.maintenance_token != maintenance_token.strip()
            or attestation.generation != generation):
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
    if len(supplied_signature) != 64:
        raise ValueError("attestation signature is malformed")
    expected_signature = hmac.new(
        signing_key, _canonical(_payload(attestation)), hashlib.sha256
    ).hexdigest()
    if not hmac.compare_digest(supplied_signature, expected_signature):
        raise ValueError("attestation signature verification failed")

    observed: dict[str, tuple[str, str, str]] = {}
    for item in attestation.writers:
        instance_id = item["instance_id"]
        if not instance_id or instance_id in observed:
            raise ValueError("attested writer identity is missing or duplicated")
        if item["state"] != "stopped":
            raise ValueError(f"writer {instance_id} is not confirmed stopped")
        values = (item["worker_kind"], item["build_id"], item["host_id"])
        if any(not value for value in values):
            raise ValueError("attested writer metadata is incomplete")
        observed[instance_id] = values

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

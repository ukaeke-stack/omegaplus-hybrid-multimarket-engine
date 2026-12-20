from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.markets.supervisor import (
    WriterIdentity,
    sign_supervisor_attestation,
    verify_supervisor_attestation,
)


NOW = datetime(2026, 12, 19, 20, 0, tzinfo=timezone.utc)
KEY = b"test-supervisor-key-material-32-bytes-minimum"
TOKEN = "maintenance-token-1"
GENERATION = 7
WRITERS = (
    WriterIdentity("results-a", "results-backfill", "build-abc", "host-1"),
    WriterIdentity("stats-a", "statistics-backfill", "build-abc", "host-1"),
)


def attestation(writers=WRITERS, **overrides):
    values = {
        "maintenance_token": TOKEN,
        "generation": GENERATION,
        "issued_at": NOW,
        "expires_at": NOW + timedelta(seconds=45),
        "fence_held": True,
        "writers": writers,
        "signing_key": KEY,
    }
    values.update(overrides)
    return sign_supervisor_attestation(**values)


def verify(value, **overrides):
    args = {
        "expected_writers": WRITERS,
        "maintenance_token": TOKEN,
        "generation": GENERATION,
        "now": NOW + timedelta(seconds=1),
        "signing_key": KEY,
    }
    args.update(overrides)
    return verify_supervisor_attestation(value, **args)


def test_exact_signed_inventory_and_fence_is_accepted():
    result = verify(attestation())
    assert result["verified"] is True
    assert result["writer_count"] == 2
    assert result["fence_held"] is True


@pytest.mark.parametrize("writers", [
    (WRITERS[0],),
    WRITERS + (WriterIdentity("unknown", "old-worker", "build-x", "host-2"),),
    (
        WriterIdentity("results-a", "results-backfill", "old-build", "host-1"),
        WRITERS[1],
    ),
])
def test_missing_unexpected_or_old_build_writer_fails_closed(writers):
    with pytest.raises(ValueError, match="inventory mismatch"):
        verify(attestation(writers=writers))


def test_duplicate_writer_ids_are_rejected_before_signing():
    with pytest.raises(ValueError, match="duplicate"):
        attestation(writers=(WRITERS[0], WRITERS[0]))


def test_wrong_maintenance_token_or_generation_is_rejected():
    value = attestation()
    with pytest.raises(ValueError, match="different maintenance generation"):
        verify(value, maintenance_token="other-token")
    with pytest.raises(ValueError, match="different maintenance generation"):
        verify(value, generation=GENERATION + 1)


def test_stale_and_expired_attestations_are_rejected():
    stale = attestation(
        issued_at=NOW - timedelta(seconds=120),
        expires_at=NOW + timedelta(seconds=120),
    )
    with pytest.raises(ValueError, match="stale"):
        verify(stale)
    expired = attestation(
        issued_at=NOW - timedelta(seconds=30),
        expires_at=NOW,
    )
    with pytest.raises(ValueError, match="expired"):
        verify(expired)


def test_tampered_inventory_or_signature_is_rejected():
    value = attestation()
    altered = replace(value, writers=tuple(
        dict(item, state="running") if item["instance_id"] == "results-a" else item
        for item in value.writers
    ))
    with pytest.raises(ValueError, match="signature"):
        verify(altered)
    with pytest.raises(ValueError, match="signature"):
        verify(replace(value, signature="0" * 64))


def test_unfenced_supervisor_cannot_issue_attestation():
    with pytest.raises(ValueError, match="fence"):
        attestation(fence_held=False)


def test_naive_times_and_weak_keys_are_rejected():
    with pytest.raises(ValueError, match="timezone-aware"):
        attestation(issued_at=datetime(2026, 12, 19, 20, 0))
    with pytest.raises(ValueError, match="32 bytes"):
        attestation(signing_key=b"short")
    with pytest.raises(ValueError, match="32 bytes"):
        verify(attestation(), signing_key=b"short")


def test_future_issue_time_beyond_clock_skew_is_rejected():
    value = attestation(
        issued_at=NOW + timedelta(seconds=30),
        expires_at=NOW + timedelta(seconds=60),
    )
    with pytest.raises(ValueError, match="future"):
        verify(value)


@pytest.mark.parametrize("changes", [
    {"generation": True},
    {"maintenance_token": None},
    {"issued_at": None},
    {"expires_at": 123},
    {"fence_held": 1},
    {"writers": None},
    {"signature": None},
])
def test_malformed_attestation_envelope_fails_with_value_error(changes):
    value = replace(attestation(), **changes)
    with pytest.raises(ValueError, match="envelope is malformed"):
        verify(value)


def test_nested_writer_mutation_invalidates_signature():
    value = attestation()
    value.writers[0]["state"] = "running"
    with pytest.raises(ValueError, match="signature verification failed"):
        verify(value)


def test_unknown_writer_fields_are_rejected():
    value = attestation()
    changed = tuple(
        {**item, "unexpected": "value"} if item["instance_id"] == "results-a" else item
        for item in value.writers
    )
    with pytest.raises(ValueError, match="inventory is malformed"):
        verify(replace(value, writers=changed))


def test_expected_writer_identity_with_missing_metadata_is_rejected():
    invalid = WriterIdentity("results-a", "results-backfill", "", "host-1")
    with pytest.raises(ValueError, match="expected writer inventory fields"):
        verify(attestation(), expected_writers=(invalid,))


def test_empty_inventory_is_accepted_only_against_explicit_empty_expected_inventory():
    value = attestation(writers=())
    result = verify(value, expected_writers=())
    assert result["verified"] is True
    assert result["writer_count"] == 0

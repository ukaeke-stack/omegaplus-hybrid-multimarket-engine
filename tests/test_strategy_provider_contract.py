from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.strategy.provider_contract import (
    PRODUCTION_CONTROL_PLANE_REQUIREMENTS,
    parse_provider_readback,
    validate_production_control_plane,
)


NOW = datetime(2026, 12, 17, 12, 0, tzinfo=timezone.utc)
GOOD = {
    "market_id": "over_2_5",
    "release_id": "release-17",
    "artifact_digest": "a" * 64,
    "observed_at": NOW.isoformat(),
    "authenticated": True,
    "consistency": "strong",
    "revision": "provider-revision-42",
}


def test_accepts_fresh_authenticated_strong_readback():
    result = parse_provider_readback(GOOD, expected_market_id="over_2_5", now=NOW)
    assert result.market_id == "over_2_5"
    assert result.artifact_digest == "a" * 64
    assert result.revision == "provider-revision-42"


@pytest.mark.parametrize("changes, message", [
    ({"market_id": "btts"}, "market mismatch"),
    ({"artifact_digest": "not-a-digest"}, "lowercase SHA-256"),
    ({"artifact_digest": "A" * 64}, "lowercase SHA-256"),
    ({"authenticated": False}, "not authenticated"),
    ({"consistency": "eventual"}, "strongly consistent"),
    ({"revision": ""}, "revision"),
    ({"observed_at": (NOW - timedelta(minutes=2)).isoformat()}, "stale"),
    ({"observed_at": (NOW + timedelta(seconds=10)).isoformat()}, "future"),
    ({"observed_at": "2026-12-17T12:00:00"}, "timezone"),
])
def test_rejects_invalid_provider_readback(changes, message):
    value = {**GOOD, **changes}
    with pytest.raises(ValueError, match=message):
        parse_provider_readback(value, expected_market_id="over_2_5", now=NOW)


def test_rejects_missing_fields_and_non_mapping():
    incomplete = dict(GOOD)
    del incomplete["revision"]
    with pytest.raises(ValueError, match="missing required fields"):
        parse_provider_readback(incomplete, expected_market_id="over_2_5", now=NOW)
    with pytest.raises(ValueError, match="must be a mapping"):
        parse_provider_readback(None, expected_market_id="over_2_5", now=NOW)


def test_production_configuration_reports_every_missing_control():
    assert validate_production_control_plane({}) == PRODUCTION_CONTROL_PLANE_REQUIREMENTS
    complete = {key: True for key in PRODUCTION_CONTROL_PLANE_REQUIREMENTS}
    assert validate_production_control_plane(complete) == ()


def test_false_or_unset_production_control_is_not_accepted():
    config = {key: True for key in PRODUCTION_CONTROL_PLANE_REQUIREMENTS}
    config["managed_key_custody"] = False
    assert validate_production_control_plane(config) == ("managed_key_custody",)


# Deterministic provider conformance harness. These tests validate the
# contract expected of an adapter; they do not certify any live provider.
import threading


class AtomicProviderHarness:
    """Thread-safe fake provider with atomic digest-bound CAS and idempotency."""

    def __init__(self):
        self.lock = threading.Lock()
        self.targets = {}
        self.operations = {}
        self.apply_count = 0
        self.timeout_after_apply = False

    def apply(self, *, market_id, release_id, digest, expected_release,
              expected_digest, idempotency_key, operation="deploy"):
        payload = (market_id, release_id, digest, expected_release,
                   expected_digest, operation)
        with self.lock:
            prior = self.operations.get(idempotency_key)
            if prior is not None:
                if prior[0] != payload:
                    raise ValueError("idempotency key payload conflict")
                return prior[1]
            current = self.targets.get(market_id, (None, None))
            if current != (expected_release, expected_digest):
                raise RuntimeError("atomic compare-and-swap conflict")
            self.apply_count += 1
            self.targets[market_id] = (release_id, digest)
            result = {"success": True, "release_id": release_id, "digest": digest}
            self.operations[idempotency_key] = (payload, result)
            if self.timeout_after_apply:
                self.timeout_after_apply = False
                raise TimeoutError("response lost after provider applied release")
            return result


def test_provider_harness_duplicate_idempotency_replays_without_double_apply():
    provider = AtomicProviderHarness()
    args = dict(market_id="over_2_5", release_id="r1", digest="a" * 64,
                expected_release=None, expected_digest=None, idempotency_key="k1")
    first = provider.apply(**args)
    second = provider.apply(**args)
    assert first == second
    assert provider.apply_count == 1


def test_provider_harness_rejects_changed_payload_for_same_idempotency_key():
    provider = AtomicProviderHarness()
    args = dict(market_id="over_2_5", release_id="r1", digest="a" * 64,
                expected_release=None, expected_digest=None, idempotency_key="k1")
    provider.apply(**args)
    with pytest.raises(ValueError, match="payload conflict"):
        provider.apply(**{**args, "digest": "b" * 64})
    assert provider.targets["over_2_5"] == ("r1", "a" * 64)
    assert provider.apply_count == 1


def test_provider_harness_rejects_stale_release_or_digest_without_mutation():
    provider = AtomicProviderHarness()
    provider.targets["over_2_5"] = ("r1", "a" * 64)
    with pytest.raises(RuntimeError, match="compare-and-swap"):
        provider.apply(
            market_id="over_2_5", release_id="r2", digest="b" * 64,
            expected_release="r1", expected_digest="wrong-digest",
            idempotency_key="k2",
        )
    assert provider.targets["over_2_5"] == ("r1", "a" * 64)
    assert provider.apply_count == 0


def test_provider_harness_concurrent_compare_and_swap_has_one_winner():
    provider = AtomicProviderHarness()
    barrier = threading.Barrier(3)
    outcomes = []

    def contender(release_id, digest, key):
        barrier.wait()
        try:
            provider.apply(
                market_id="over_2_5", release_id=release_id, digest=digest,
                expected_release=None, expected_digest=None, idempotency_key=key,
            )
            outcomes.append("applied")
        except RuntimeError:
            outcomes.append("conflict")

    threads = [
        threading.Thread(target=contender, args=("r1", "a" * 64, "k1")),
        threading.Thread(target=contender, args=("r2", "b" * 64, "k2")),
    ]
    for thread in threads:
        thread.start()
    barrier.wait()
    for thread in threads:
        thread.join(timeout=2)
    assert sorted(outcomes) == ["applied", "conflict"]
    assert provider.apply_count == 1
    assert provider.targets["over_2_5"] in (("r1", "a" * 64), ("r2", "b" * 64))


def test_provider_harness_timeout_after_apply_is_safely_reconciled_by_replay():
    provider = AtomicProviderHarness()
    provider.timeout_after_apply = True
    args = dict(market_id="over_2_5", release_id="r1", digest="a" * 64,
                expected_release=None, expected_digest=None, idempotency_key="k1")
    with pytest.raises(TimeoutError, match="response lost"):
        provider.apply(**args)
    replay = provider.apply(**args)
    assert replay["success"] is True
    assert provider.apply_count == 1
    assert provider.targets["over_2_5"] == ("r1", "a" * 64)

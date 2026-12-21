from datetime import datetime, timezone

import pytest

from omegaplus_engine.data.fixture_binding_registry import FixtureBindingRegistry
from omegaplus_engine.data.reviewed_poll_dispatch import (
    DiscoveredProviderFixture,
    dispatch_approved_fixture_polls,
)

NOW = datetime(2026, 12, 21, 12, 0, tzinfo=timezone.utc)
PROVIDER = "api-football-results-poll"


class FakePoller:
    def __init__(self):
        self.calls = []

    def poll_fixture(self, fixture_id, *, canonical_fixture_id=None, provenance=None):
        self.calls.append((fixture_id, canonical_fixture_id, provenance))
        return {"fixture": fixture_id, "canonical": canonical_fixture_id}


def approve(registry, fixture_id="123", canonical="match-abc"):
    registry.record_decision(
        provider_id=PROVIDER,
        provider_fixture_id=fixture_id,
        canonical_fixture_id=canonical,
        decision="approved",
        reviewer="reviewer",
        provenance="manual_identity_review",
        rationale="Provider fixture identity checked against official schedule",
        decided_at=NOW,
    )


def test_dispatch_is_disabled_by_default_and_makes_no_poller_calls(tmp_path):
    registry = FixtureBindingRegistry(tmp_path / "bindings.sqlite")
    poller = FakePoller()
    candidates = [DiscoveredProviderFixture(PROVIDER, "123")]
    outcomes = dispatch_approved_fixture_polls(candidates, registry=registry, poller=poller)
    assert [item.status for item in outcomes] == ["disabled"]
    assert poller.calls == []


def test_enabled_dispatch_requires_exact_approved_binding(tmp_path):
    registry = FixtureBindingRegistry(tmp_path / "bindings.sqlite")
    approve(registry)
    poller = FakePoller()
    outcomes = dispatch_approved_fixture_polls(
        [DiscoveredProviderFixture(PROVIDER, "123"),
         DiscoveredProviderFixture(PROVIDER, "124")],
        enabled=True, registry=registry, poller=poller,
    )
    assert [item.status for item in outcomes] == ["polled", "unreviewed_or_revoked"]
    assert poller.calls == [("123", "match-abc", {})]


def test_revocation_blocks_later_dispatch(tmp_path):
    registry = FixtureBindingRegistry(tmp_path / "bindings.sqlite")
    approve(registry)
    registry.record_decision(
        provider_id=PROVIDER, provider_fixture_id="123",
        canonical_fixture_id="match-abc", decision="revoked",
        reviewer="reviewer-2", provenance="manual_recheck",
        rationale="Identity mismatch discovered", decided_at=datetime(2026, 12, 21, 13, tzinfo=timezone.utc),
    )
    poller = FakePoller()
    result = dispatch_approved_fixture_polls(
        [DiscoveredProviderFixture(PROVIDER, "123")],
        enabled=True, registry=registry, poller=poller,
    )
    assert result[0].status == "unreviewed_or_revoked"
    assert poller.calls == []


def test_provider_mismatch_never_queries_binding_or_polls(tmp_path):
    registry = FixtureBindingRegistry(tmp_path / "bindings.sqlite")
    poller = FakePoller()
    result = dispatch_approved_fixture_polls(
        [DiscoveredProviderFixture("another-provider", "123")],
        enabled=True, registry=registry, poller=poller,
    )
    assert result[0].status == "provider_mismatch"
    assert poller.calls == []


def test_duplicate_discovery_identity_is_rejected_before_polling(tmp_path):
    registry = FixtureBindingRegistry(tmp_path / "bindings.sqlite")
    poller = FakePoller()
    duplicate = DiscoveredProviderFixture(PROVIDER, "123")
    with pytest.raises(ValueError, match="duplicate"):
        dispatch_approved_fixture_polls(
            [duplicate, duplicate], enabled=True, registry=registry, poller=poller,
        )
    assert poller.calls == []


def test_invalid_enable_flag_is_rejected(tmp_path):
    registry = FixtureBindingRegistry(tmp_path / "bindings.sqlite")
    with pytest.raises(ValueError, match="boolean"):
        dispatch_approved_fixture_polls(
            [], enabled="yes", registry=registry, poller=FakePoller(),
        )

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

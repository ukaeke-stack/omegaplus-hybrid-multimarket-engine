from datetime import datetime, timezone
import pytest
from omegaplus_engine.markets.polling import ProviderPollingRegistry

NOW = datetime(2026, 12, 18, 9, 0, tzinfo=timezone.utc)

def make_registry(tmp_path, authorizer):
    registry = ProviderPollingRegistry(tmp_path / "polling.sqlite", reviewer_authorizer=authorizer)
    allowed = frozenset({"feed"})
    registry.register("feed", 60, authorized_providers=allowed, now=NOW)
    token = registry.claim_due("feed", authorized_providers=allowed, now=NOW)
    registry.quarantine("feed", lease_token=token, reason_code="invalid_snapshot", actor="scheduler", now=NOW)
    return registry

def test_authorizer_exception_fails_closed(tmp_path):
    def unavailable(_reviewer):
        raise RuntimeError("identity service unavailable")
    registry = make_registry(tmp_path, unavailable)
    with pytest.raises(PermissionError, match="could not be verified"):
        registry.clear_quarantine("feed", reviewed_by="reviewer", reason="evidence corrected", now=NOW)
    assert registry.health("feed")["quarantined_at"] is not None
    assert registry.events("feed")[-1]["event_type"] == "quarantined"

@pytest.mark.parametrize(("reviewed_by", "reason"), [
    ("r" * 121, "valid reason"),
    ("reviewer", "x" * 121),
])
def test_oversized_review_fields_rejected(tmp_path, reviewed_by, reason):
    registry = make_registry(tmp_path, lambda _reviewer: True)
    with pytest.raises(ValueError, match="at most 120 characters"):
        registry.clear_quarantine("feed", reviewed_by=reviewed_by, reason=reason, now=NOW)
    assert registry.health("feed")["quarantined_at"] is not None

def test_review_fields_trimmed_before_authorization_and_audit(tmp_path):
    seen = []
    def authorize(reviewer):
        seen.append(reviewer)
        return reviewer == "trusted"
    registry = make_registry(tmp_path, authorize)
    registry.clear_quarantine("feed", reviewed_by="  trusted  ", reason="  source mapping fixed  ", now=NOW)
    event = registry.events("feed")[-1]
    assert seen == ["trusted"]
    assert event["actor"] == "trusted"
    assert event["reason_code"] == "source mapping fixed"

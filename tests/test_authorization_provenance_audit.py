import json
from datetime import datetime, timezone

import pytest

from omegaplus_engine.data.authorization_provenance_audit import (
    audit_authorization_provenance,
    reconstruct_authorization_fingerprint,
)
from omegaplus_engine.data.provider_authorization import ProviderAuthorization


def authorization():
    return ProviderAuthorization(
        source_name="api-football",
        approval_reference="approval-1",
        rights_review_reference="review-1",
        terms_version="terms-v2",
        effective_from_utc=datetime(2026, 12, 1, tzinfo=timezone.utc),
        effective_until_utc=datetime(2027, 1, 1, tzinfo=timezone.utc),
        approved_competitions=frozenset({"League A", "League B"}),
        permitted_purposes=frozenset({"collection", "retention"}),
        reviewer_id="reviewer-1",
        reviewed_at_utc=datetime(2026, 11, 30, tzinfo=timezone.utc),
    )


def persisted_row(auth=None):
    auth = auth or authorization()
    return {
        "source": auth.source_name,
        "approval_reference": auth.approval_reference,
        "rights_review_reference": auth.rights_review_reference,
        "authorization_valid_from_utc": "2026-12-01T00:00:00Z",
        "authorization_valid_until_utc": "2027-01-01T00:00:00Z",
        "terms_version": auth.terms_version,
        "reviewer_id": auth.reviewer_id,
        "reviewed_at_utc": "2026-11-30T00:00:00Z",
        "authorization_fingerprint": auth.authorization_fingerprint,
        "approved_competitions_json": json.dumps(sorted(auth.approved_competitions), separators=(",", ":")),
        "permitted_purposes_json": json.dumps(sorted(auth.permitted_purposes), separators=(",", ":")),
    }


def test_reconstructs_provider_authorization_fingerprint():
    row = persisted_row()
    assert reconstruct_authorization_fingerprint(row) == row["authorization_fingerprint"]


def test_audit_accepts_authorized_and_legacy_rows_without_backfilling():
    result = audit_authorization_provenance([persisted_row(), {"source": "old-provider"}])
    assert result["status"] == "clean"
    assert result["authorized_valid"] == 1
    assert result["legacy_unscoped"] == 1
    assert result["invalid"] == 0
    assert result["legal_rights_verified"] is False


def test_audit_detects_fingerprint_mismatch():
    row = persisted_row()
    row["reviewer_id"] = "tampered-reviewer"
    result = audit_authorization_provenance([row])
    assert result["status"] == "review_required"
    assert result["invalid"] == 1
    assert "does not match" in result["findings"][0]["reason"]


def test_audit_rejects_partial_authorization_metadata():
    row = persisted_row()
    row["permitted_purposes_json"] = None
    result = audit_authorization_provenance([row])
    assert result["invalid"] == 1
    assert "permitted_purposes_json" in result["findings"][0]["reason"]


@pytest.mark.parametrize("bad", ['["League B","League A"]', '["League A","League A"]', "{}", "not-json"])
def test_reconstruction_rejects_noncanonical_competition_scopes(bad):
    row = persisted_row()
    row["approved_competitions_json"] = bad
    with pytest.raises(ValueError, match="sorted unique|invalid JSON"):
        reconstruct_authorization_fingerprint(row)

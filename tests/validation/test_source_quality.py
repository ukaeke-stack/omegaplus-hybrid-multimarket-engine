import pytest

from omegaplus_engine.validation.source_quality import audit_source_quality


def row(source="provider_a", retrieved="2025-01-01T18:00:00Z",
        evidence="https://example.test/match/1"):
    return {
        "source_id": source,
        "kickoff_utc": "2025-01-01T15:00:00Z",
        "retrieved_at_utc": retrieved,
        "evidence_ref": evidence,
    }


def test_reports_source_mix_provenance_rates_and_retrieval_lag():
    report = audit_source_quality(
        [row(), row(source="provider_b", retrieved="2025-01-01T20:00:00Z")],
        source_rights_states={"provider_a": "research_only_permission_required"},
    )
    assert report["distinct_sources"] == 2
    assert report["source_record_counts"] == {"provider_a": 1, "provider_b": 1}
    assert report["source_attribution_rate"] == 1
    assert report["retrieval_timestamp_rate"] == 1
    assert report["evidence_reference_rate"] == 1
    assert report["retrieval_lag_hours"]["mean"] == 4
    assert report["rights_unknown_sources"] == ["provider_b"]
    assert report["forecast_weighting_applied"] is False


def test_missing_provenance_is_counted_not_silently_repaired():
    item = row()
    item["source_id"] = ""
    item["retrieved_at_utc"] = None
    item["evidence_ref"] = ""
    report = audit_source_quality([item])
    assert report["status"] == "incomplete_provenance"
    assert report["missing_source_records"] == 1
    assert report["missing_retrieval_timestamps"] == 1
    assert report["missing_evidence_references"] == 1
    assert report["rights_unknown_sources"] == []


def test_rejects_naive_timestamps_and_retrieval_before_kickoff():
    item = row(retrieved="2025-01-01T14:00:00Z")
    with pytest.raises(ValueError, match="precedes kickoff"):
        audit_source_quality([item])
    item = row(retrieved="2025-01-01T18:00:00")
    with pytest.raises(ValueError, match="include a timezone"):
        audit_source_quality([item])


def test_rejects_unknown_rights_state_value():
    with pytest.raises(ValueError, match="unsupported rights state"):
        audit_source_quality([row()], source_rights_states={"provider_a": "approved"})


def test_normalizes_source_ids_before_counting_and_rights_lookup():
    report = audit_source_quality(
        [row(source=" provider_a "), row(source="provider_a")],
        source_rights_states={" provider_a ": "permission_pending"},
    )
    assert report["source_record_counts"] == {"provider_a": 2}
    assert report["rights_states_by_source"] == {"permission_pending": 1}


@pytest.mark.parametrize("registry", [[], "provider_a", 42])
def test_rejects_non_mapping_rights_registry(registry):
    with pytest.raises(ValueError, match="must be a mapping"):
        audit_source_quality([row()], source_rights_states=registry)


def test_rejects_invalid_rights_registry_entries_even_when_unobserved():
    with pytest.raises(ValueError, match="non-empty strings"):
        audit_source_quality([row()], source_rights_states={" ": "unknown"})
    with pytest.raises(ValueError, match="unsupported rights state"):
        audit_source_quality([row()], source_rights_states={"unused": "approved"})


def test_rejects_rights_ids_that_collide_after_whitespace_normalization():
    registry = {
        "provider_a": "unknown",
        " provider_a ": "permission_pending",
    }
    with pytest.raises(ValueError, match="duplicate rights registry source ID"):
        audit_source_quality([row()], source_rights_states=registry)


def test_distinct_source_labels_do_not_claim_provider_independence():
    report = audit_source_quality([row(), row(source="provider_b")])
    assert any("do not prove independent providers" in item for item in report["limitations"])

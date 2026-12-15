import copy

import pytest

from omegaplus_engine.labels.training_source_registry import audit_training_source_registry


def _row(target, source):
    return {
        "target_match_id": target,
        "feature_provenance": {"form": [{
            "source_id": source, "source_url": "https://data.provider.test/matches",
        }]},
        "label_provenance": {
            "source_id": source, "source_url": "https://data.provider.test/results",
        },
    }


def _dataset():
    return {"dataset_fingerprint": "f" * 64, "splits": {
        "train": [_row("a", "provider-data")],
        "validation": [_row("b", "provider-data")],
        "test": [_row("c", "provider-data")],
    }}


def _registry():
    return {"sources": {"provider-data": {
        "provider_id": "provider-1",
        "provider_name": "Example Data Provider",
        "canonical_domain": "provider.test",
        "verification_status": "verified",
        "identity_evidence_refs": ["evidence:identity"],
        "licence_evidence_refs": ["evidence:licence"],
        "verified_at_utc": "2026-12-01T00:00:00Z",
        "review_expires_at_utc": "2027-01-01T00:00:00Z",
        "reliability_assessments": [{
            "score": 0.9, "sample_size": 500,
            "assessed_at_utc": "2026-12-10T00:00:00Z",
            "methodology_id": "methodology-v1",
            "evidence_ref": "evidence:reliability",
        }],
    }}}


def _policy():
    return {
        "minimum_reliability_score": 0.8,
        "minimum_reliability_sample_size": 100,
        "maximum_reliability_age_days": 30,
        "require_verified_provider": True,
        "require_domain_match": True,
    }


def test_verified_registry_entry_with_current_evidence_passes():
    report = audit_training_source_registry(
        _dataset(), registry=_registry(), policy=_policy(), as_of_utc="2026-12-15T00:00:00Z"
    )
    assert report["passed"] is True
    assert report["sources"]["provider-data"]["selected_reliability_assessment"]["sample_size"] == 500
    assert report["provider_identity_independently_authenticated"] is False


def test_expired_review_and_unverified_provider_fail_closed():
    registry = _registry()
    entry = registry["sources"]["provider-data"]
    entry["verification_status"] = "unverified"
    entry["review_expires_at_utc"] = "2026-12-14T00:00:00Z"
    report = audit_training_source_registry(
        _dataset(), registry=registry, policy=_policy(), as_of_utc="2026-12-15T00:00:00Z"
    )
    issues = report["sources"]["provider-data"]["issues"]
    assert "provider_not_verified" in issues
    assert "provider_review_expired" in issues


def test_domain_mismatch_and_weak_reliability_are_rejected():
    registry = _registry()
    entry = registry["sources"]["provider-data"]
    entry["canonical_domain"] = "other.test"
    entry["reliability_assessments"][0]["score"] = 0.2
    report = audit_training_source_registry(
        _dataset(), registry=registry, policy=_policy(), as_of_utc="2026-12-15T00:00:00Z"
    )
    issues = report["sources"]["provider-data"]["issues"]
    assert "source_url_domain_mismatch" in issues
    assert "no_reliability_assessment_meets_policy" in issues


def test_missing_registry_entry_is_reported():
    report = audit_training_source_registry(
        _dataset(), registry={"sources": {}}, policy=_policy(), as_of_utc="2026-12-15T00:00:00Z"
    )
    assert "provider-data:registry_entry_missing" in report["failures"]


def test_deterministic_and_does_not_mutate_inputs():
    dataset, registry = _dataset(), _registry()
    before_dataset, before_registry = copy.deepcopy(dataset), copy.deepcopy(registry)
    kwargs = {"registry": registry, "policy": _policy(), "as_of_utc": "2026-12-15T00:00:00Z"}
    first = audit_training_source_registry(dataset, **kwargs)
    second = audit_training_source_registry(dataset, **kwargs)
    assert first["source_registry_report_fingerprint"] == second["source_registry_report_fingerprint"]
    assert dataset == before_dataset and registry == before_registry


@pytest.mark.parametrize("key,value", [
    ("minimum_reliability_score", 1.5),
    ("minimum_reliability_sample_size", 0),
    ("require_domain_match", "true"),
])
def test_invalid_policy_is_rejected(key, value):
    policy = dict(_policy(), **{key: value})
    with pytest.raises(ValueError):
        audit_training_source_registry(
            _dataset(), registry=_registry(), policy=policy, as_of_utc="2026-12-15T00:00:00Z"
        )


def test_naive_as_of_timestamp_is_rejected():
    with pytest.raises(ValueError):
        audit_training_source_registry(
            _dataset(), registry=_registry(), policy=_policy(), as_of_utc="2026-12-15T00:00:00"
        )

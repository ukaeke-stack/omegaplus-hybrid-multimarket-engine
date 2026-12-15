import copy

import pytest

from omegaplus_engine.labels.training_source_provenance import audit_training_source_provenance


def _record(source):
    return {
        "match_id": f"source-match-{source}",
        "available_at_utc": "2024-08-01T12:00:00Z",
        "availability_evidence_ref": "evidence:record",
        "source_id": source,
        "source_url": f"https://{source}.example.test/data",
        "licence_reference": "licence:reference",
    }


def _row(target, feature_source, label_source="results-provider"):
    return {
        "target_match_id": target,
        "feature_provenance": {"form": [_record(feature_source)]},
        "label_provenance": {
            "available_at_utc": "2024-08-02T18:00:00Z",
            "availability_evidence_ref": "evidence:label",
            "source_id": label_source,
            "source_url": "https://results.example.test/match",
            "licence_reference": "licence:results",
            "result_status": "final",
        },
    }


def _dataset():
    return {"dataset_fingerprint": "e" * 64, "splits": {
        "train": [_row("a", "features-a"), _row("b", "features-b")],
        "validation": [_row("c", "features-a"), _row("d", "features-b")],
        "test": [_row("e", "features-a"), _row("f", "features-b")],
    }}


def _policy():
    return {
        "minimum_distinct_feature_sources_per_split": 2,
        "minimum_distinct_label_sources_per_split": 1,
        "maximum_single_feature_source_share": 0.5,
        "maximum_single_label_source_share": 1.0,
        "require_https_source_urls": True,
    }


def test_complete_provenance_passes_explicit_policy_but_does_not_claim_truth():
    report = audit_training_source_provenance(_dataset(), policy=_policy())
    assert report["passed"] is True
    assert report["provider_accuracy_assessed"] is False
    assert report["licence_rights_verified"] is False
    assert report["model_training_authorized"] is False


def test_missing_licence_and_source_url_fail_provenance_gate():
    data = _dataset()
    record = data["splits"]["train"][0]["feature_provenance"]["form"][0]
    record["licence_reference"] = ""
    record["source_url"] = "http://insecure.example.test"
    report = audit_training_source_provenance(data, policy=_policy())
    assert "train:provenance_fields_complete_failed" in report["failures"]
    assert report["splits"]["train"]["evidence_gaps"]["missing_licence_reference"] == 1
    assert report["splits"]["train"]["evidence_gaps"]["source_url_non_https"] == 1


def test_source_concentration_and_diversity_are_gated():
    data = _dataset()
    for row in data["splits"]["train"]:
        row["feature_provenance"]["form"][0]["source_id"] = "single-provider"
    report = audit_training_source_provenance(data, policy=_policy())
    assert "train:feature_source_diversity_failed" in report["failures"]
    assert "train:feature_source_concentration_failed" in report["failures"]


def test_deterministic_and_read_only():
    data = _dataset()
    before = copy.deepcopy(data)
    first = audit_training_source_provenance(data, policy=_policy())
    second = audit_training_source_provenance(data, policy=_policy())
    assert first["source_provenance_report_fingerprint"] == second["source_provenance_report_fingerprint"]
    assert data == before


@pytest.mark.parametrize("key,value", [
    ("minimum_distinct_feature_sources_per_split", 0),
    ("maximum_single_label_source_share", 1.1),
    ("require_https_source_urls", "yes"),
])
def test_invalid_policy_rejected(key, value):
    policy = dict(_policy(), **{key: value})
    with pytest.raises(ValueError):
        audit_training_source_provenance(_dataset(), policy=policy)

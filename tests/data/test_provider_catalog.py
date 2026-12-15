import json

import pytest

from omegaplus_engine.data.provider_catalog import (
    ProviderProfile,
    load_provider_catalog,
    summarize_provider_catalog,
)


def profile(**overrides):
    values = {"source_id": "provider_a", "provider_kind": "data_api"}
    values.update(overrides)
    return ProviderProfile(**values)


def test_capability_claims_default_to_unknown_and_do_not_imply_rights():
    item = profile()
    assert item.historical_depth == "unknown"
    assert item.live_data == "unknown"
    assert item.competition_coverage == "unknown"
    assert item.terms_review == "not_reviewed"
    assert item.evidence_refs == ()


def test_verified_capability_requires_evidence():
    with pytest.raises(ValueError, match="require evidence_refs"):
        profile(live_data="verified")


def test_documented_capability_can_be_recorded_without_claiming_verification():
    item = profile(live_data="documented", evidence_refs=("https://example.test/docs",))
    assert item.live_data == "documented"


def test_unknown_domains_and_delivery_modes_are_rejected():
    with pytest.raises(ValueError, match="data_domains contains"):
        profile(data_domains=("xG",))
    with pytest.raises(ValueError, match="delivery_modes contains"):
        profile(delivery_modes=("scrape_everything",))


def test_catalog_rejects_unknown_and_duplicate_source_ids(tmp_path):
    path = tmp_path / "providers.json"
    path.write_text(json.dumps([
        {"source_id": "missing", "provider_kind": "data_api"}
    ]), encoding="utf-8")
    with pytest.raises(ValueError, match="unknown source_id"):
        load_provider_catalog(path, known_source_ids={"provider_a"})

    path.write_text(json.dumps([
        {"source_id": "provider_a", "provider_kind": "data_api"},
        {"source_id": "provider_a", "provider_kind": "livescore_platform"},
    ]), encoding="utf-8")
    with pytest.raises(ValueError, match="duplicate source_id"):
        load_provider_catalog(path, known_source_ids={"provider_a"})


def test_catalog_requires_arrays_for_list_fields(tmp_path):
    path = tmp_path / "providers.json"
    path.write_text(json.dumps([{
        "source_id": "provider_a",
        "provider_kind": "data_api",
        "data_domains": "live_scores",
    }]), encoding="utf-8")
    with pytest.raises(ValueError, match="data_domains must be an array"):
        load_provider_catalog(path, known_source_ids={"provider_a"})


def test_summary_is_deterministic_and_does_not_upgrade_evidence():
    item = profile(
        data_domains=("fixtures", "results", "live_scores"),
        live_data="documented",
        evidence_refs=("https://example.test/docs",),
    )
    summary = summarize_provider_catalog({"provider_a": item})
    assert summary["provider_count"] == 1
    assert summary["data_domain_provider_counts"]["live_scores"] == 1
    assert summary["capability_evidence_state_counts"]["documented"] == 1
    assert summary["terms_review_states"]["not_reviewed"] == 1

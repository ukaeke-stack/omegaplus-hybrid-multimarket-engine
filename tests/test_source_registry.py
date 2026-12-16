import json

import pytest

from omegaplus_engine.data.source_registry import (
    enabled_sources,
    load_source_registry,
)


def test_loads_registry_and_keeps_sources_disabled_by_default(tmp_path):
    path = tmp_path / "sources.json"
    path.write_text(json.dumps([{
        "source_id": "demo",
        "provider_name": "Demo Provider",
        "source_type": "public_dataset",
        "enabled": False,
    }]), encoding="utf-8")
    registry = load_source_registry(path)
    assert list(registry) == ["demo"]
    assert enabled_sources(registry) == ()


def test_rejects_duplicate_source_ids(tmp_path):
    path = tmp_path / "sources.json"
    item = {
        "source_id": "demo",
        "provider_name": "Demo Provider",
        "source_type": "public_dataset",
    }
    path.write_text(json.dumps([item, item]), encoding="utf-8")
    with pytest.raises(ValueError, match="duplicate source_id"):
        load_source_registry(path)


def test_rejects_unknown_source_type(tmp_path):
    path = tmp_path / "sources.json"
    path.write_text(json.dumps([{
        "source_id": "demo",
        "provider_name": "Demo Provider",
        "source_type": "unknown",
    }]), encoding="utf-8")
    with pytest.raises(ValueError, match="unsupported source_type"):
        load_source_registry(path)


def test_approved_terms_require_review_timestamp_reference_and_permitted_use(tmp_path):
    path = tmp_path / "sources.json"
    path.write_text(json.dumps([{
        "source_id": "demo",
        "provider_name": "Demo Provider",
        "source_type": "licensed_feed",
        "terms_status": "approved",
        "permitted_uses": ["fixture_ingestion"],
    }]), encoding="utf-8")
    with pytest.raises(ValueError, match="terms_reviewed_at_utc and terms_review_reference"):
        load_source_registry(path)


def test_registry_rejects_unknown_permitted_use(tmp_path):
    path = tmp_path / "sources.json"
    path.write_text(json.dumps([{
        "source_id": "demo",
        "provider_name": "Demo Provider",
        "source_type": "licensed_feed",
        "permitted_uses": ["prediction_magic"],
    }]), encoding="utf-8")
    with pytest.raises(ValueError, match="unsupported permitted uses"):
        load_source_registry(path)


def test_approved_terms_require_timezone_aware_review_timestamp(tmp_path):
    path = tmp_path / "sources.json"
    path.write_text(json.dumps([{
        "source_id": "demo",
        "provider_name": "Demo Provider",
        "source_type": "licensed_feed",
        "terms_status": "approved",
        "terms_reviewed_at_utc": "2026-12-16T12:00:00",
        "terms_review_reference": "review-123",
        "permitted_uses": ["fixture_ingestion"],
    }]), encoding="utf-8")
    with pytest.raises(ValueError, match="must include a timezone"):
        load_source_registry(path)



def test_approved_terms_reject_blank_review_reference(tmp_path):
    path = tmp_path / "sources.json"
    path.write_text(json.dumps([{
        "source_id": "demo",
        "provider_name": "Demo Provider",
        "source_type": "licensed_feed",
        "terms_status": "approved",
        "terms_reviewed_at_utc": "2026-12-16T12:00:00Z",
        "terms_review_reference": "   ",
        "permitted_uses": ["fixture_ingestion"],
    }]), encoding="utf-8")
    with pytest.raises(ValueError, match="terms_review_reference must be a non-empty string"):
        load_source_registry(path)

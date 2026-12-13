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

def test_enabled_source_requires_explicit_licence_and_use_metadata(tmp_path):
    path = tmp_path / "sources.json"
    path.write_text(json.dumps([{
        "source_id": "demo", "provider_name": "Demo Provider",
        "source_type": "public_dataset", "enabled": True,
    }]), encoding="utf-8")
    with pytest.raises(ValueError, match="enabled source requires reviewed licence metadata"):
        load_source_registry(path)


def test_enabled_source_accepts_complete_review_metadata(tmp_path):
    path = tmp_path / "sources.json"
    path.write_text(json.dumps([{
        "source_id": "demo", "provider_name": "Demo Provider",
        "source_type": "public_dataset", "enabled": True,
        "license_id": "CC-BY-4.0",
        "attribution": "Credit Demo Provider and link to the source.",
        "commercial_use_allowed": True,
        "redistribution_policy": "Attribution required; retain licence notice.",
        "terms_reviewed_on": "2026-12-13",
        "terms_url": "https://example.org/terms",
    }]), encoding="utf-8")
    registry = load_source_registry(path)
    assert [source.source_id for source in enabled_sources(registry)] == ["demo"]


def test_invalid_terms_review_date_is_rejected(tmp_path):
    path = tmp_path / "sources.json"
    path.write_text(json.dumps([{
        "source_id": "demo", "provider_name": "Demo Provider",
        "source_type": "public_dataset", "terms_reviewed_on": "13-12-2026",
    }]), encoding="utf-8")
    with pytest.raises(ValueError, match="ISO date"):
        load_source_registry(path)


def test_invalid_metadata_url_is_rejected(tmp_path):
    path = tmp_path / "sources.json"
    path.write_text(json.dumps([{
        "source_id": "demo", "provider_name": "Demo Provider",
        "source_type": "public_dataset", "terms_url": "javascript:alert(1)",
    }]), encoding="utf-8")
    with pytest.raises(ValueError, match="absolute HTTP"):
        load_source_registry(path)


def test_terms_review_date_must_be_a_string(tmp_path):
    path = tmp_path / "sources.json"
    path.write_text(json.dumps([{
        "source_id": "demo", "provider_name": "Demo Provider",
        "source_type": "public_dataset", "terms_reviewed_on": 20261213,
    }]), encoding="utf-8")
    with pytest.raises(ValueError, match="ISO date string"):
        load_source_registry(path)


def test_repository_registry_keeps_all_sources_disabled():
    from pathlib import Path

    registry_path = Path(__file__).parents[1] / "config" / "data-sources.json"
    registry = load_source_registry(registry_path)
    assert registry
    assert enabled_sources(registry) == ()


@pytest.mark.parametrize("field,value", [
    ("enabled", "false"),
    ("commercial_use_allowed", "true"),
])
def test_boolean_policy_fields_reject_strings(tmp_path, field, value):
    item = {
        "source_id": "demo", "provider_name": "Demo Provider",
        "source_type": "public_dataset", field: value,
    }
    path = tmp_path / "sources.json"
    path.write_text(json.dumps([item]), encoding="utf-8")
    with pytest.raises(ValueError, match="must be a boolean"):
        load_source_registry(path)

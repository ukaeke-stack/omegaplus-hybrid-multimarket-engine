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
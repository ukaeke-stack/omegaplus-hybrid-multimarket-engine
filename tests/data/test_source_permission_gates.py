import json

import pytest

from omegaplus_engine.data.source_registry import (
    DataSource,
    load_source_registry,
    require_source_permission,
)


def source(**overrides):
    values = {
        "source_id": "sample",
        "provider_name": "Sample Provider",
        "source_type": "public_dataset",
        "enabled": True,
    }
    values.update(overrides)
    return DataSource(**values)


def test_acquisition_enablement_does_not_grant_training_or_commercial_use():
    item = source()
    require_source_permission(item, "acquisition")
    require_source_permission(item, "research")
    with pytest.raises(PermissionError, match="not approved for model training"):
        require_source_permission(item, "model_training")
    with pytest.raises(PermissionError, match="not approved for commercial use"):
        require_source_permission(item, "commercial_use")


def test_training_approval_does_not_grant_commercial_use():
    item = source(training_approved=True)
    require_source_permission(item, "model_training")
    with pytest.raises(PermissionError, match="not approved for commercial use"):
        require_source_permission(item, "commercial_use")


def test_commercial_approval_is_independent_of_training_approval():
    item = source(commercial_approved=True)
    require_source_permission(item, "commercial_use")
    with pytest.raises(PermissionError, match="not approved for model training"):
        require_source_permission(item, "model_training")


def test_disabled_source_is_rejected_for_every_purpose():
    item = source(enabled=False, training_approved=True, commercial_approved=True)
    for purpose in ("acquisition", "research", "model_training", "commercial_use"):
        with pytest.raises(PermissionError, match="is disabled"):
            require_source_permission(item, purpose)


def test_registry_defaults_all_approvals_to_false(tmp_path):
    registry_file = tmp_path / "sources.json"
    registry_file.write_text(json.dumps([{
        "source_id": "football_data_co_uk",
        "provider_name": "Football-Data.co.uk",
        "source_type": "public_dataset",
        "enabled": False,
    }]), encoding="utf-8")
    loaded = load_source_registry(registry_file)
    item = loaded["football_data_co_uk"]
    assert item.enabled is False
    assert item.training_approved is False
    assert item.commercial_approved is False


def test_non_boolean_approval_flags_are_rejected():
    with pytest.raises(ValueError, match="training_approved must be a boolean"):
        source(training_approved="yes")


def test_unknown_purpose_is_rejected():
    with pytest.raises(ValueError, match="unsupported source purpose"):
        require_source_permission(source(), "prediction")

from copy import deepcopy

import pytest

from omegaplus_engine.data.source_registry import DataSource
from omegaplus_engine.data.provenance import (
    build_source_provenance_attestation,
    verify_source_provenance_attestation,
)


def _source(*, enabled=True, provider_name="Example Provider"):
    return DataSource(
        source_id="example",
        provider_name=provider_name,
        source_type="public_dataset",
        terms_url="https://example.test/terms",
        enabled=enabled,
    )


def _manifest():
    return {
        "manifest_version": 1,
        "source_id": "example",
        "source_sha256": "a" * 64,
        "canonical_records_sha256": "b" * 64,
        "row_count": 12,
    }


def test_attestation_binds_enabled_registry_entry_and_manifest():
    source = _source()
    registry = {source.source_id: source}
    manifest = _manifest()
    attestation = build_source_provenance_attestation(manifest, source)
    assert attestation["assurance_level"] == "local_integrity_only"
    verify_source_provenance_attestation(attestation, manifest, registry)


def test_attestation_rejects_disabled_source():
    with pytest.raises(ValueError, match="enabled"):
        build_source_provenance_attestation(_manifest(), _source(enabled=False))


def test_attestation_rejects_manifest_source_mismatch():
    manifest = _manifest()
    manifest["source_id"] = "other"
    with pytest.raises(ValueError, match="source_id"):
        build_source_provenance_attestation(manifest, _source())


def test_verification_rejects_changed_manifest():
    source = _source()
    manifest = _manifest()
    attestation = build_source_provenance_attestation(manifest, source)
    changed = deepcopy(manifest)
    changed["source_sha256"] = "c" * 64
    with pytest.raises(ValueError, match="does not match"):
        verify_source_provenance_attestation(attestation, changed, {"example": source})


def test_verification_rejects_changed_registry_entry():
    manifest = _manifest()
    attestation = build_source_provenance_attestation(manifest, _source())
    changed_source = _source(provider_name="Unreviewed Provider")
    with pytest.raises(ValueError, match="does not match"):
        verify_source_provenance_attestation(
            attestation, manifest, {"example": changed_source}
        )


def test_verification_rejects_unknown_or_disabled_registry_source():
    manifest = _manifest()
    source = _source()
    attestation = build_source_provenance_attestation(manifest, source)
    with pytest.raises(ValueError, match="not present"):
        verify_source_provenance_attestation(attestation, manifest, {})
    with pytest.raises(ValueError, match="not enabled"):
        verify_source_provenance_attestation(
            attestation, manifest, {"example": _source(enabled=False)}
        )


def test_attestation_rejects_missing_manifest_integrity_fields():
    with pytest.raises(ValueError, match="missing required field"):
        build_source_provenance_attestation({"source_id": "example"}, _source())

from dataclasses import replace
from datetime import datetime, timezone

import pytest

from omegaplus_engine.strategy.approved_evidence import build_approved_evidence_manifest
from omegaplus_engine.strategy.execution_gateway import authorize_approved_research_execution
from test_strategy_approved_evidence import setup_approved_registry


def test_gateway_issues_deterministic_research_only_permit():
    registry, experiment_id = setup_approved_registry()
    manifest = build_approved_evidence_manifest(registry, experiment_id)

    first = authorize_approved_research_execution(registry, manifest)
    second = authorize_approved_research_execution(registry, manifest)

    assert first == second
    assert first.scope == "controlled_research_replay"
    assert first.evidence_manifest_fingerprint == manifest.manifest_fingerprint
    assert first.experiment_id == experiment_id
    registry.close()


def test_gateway_rejects_forged_manifest_fields():
    registry, experiment_id = setup_approved_registry()
    manifest = build_approved_evidence_manifest(registry, experiment_id)
    forged = replace(manifest, candidate_id="candidate:forged")

    with pytest.raises(ValueError, match="stale or does not match"):
        authorize_approved_research_execution(registry, forged)
    registry.close()


def test_gateway_rejects_retired_evidence_at_execution_boundary():
    registry, experiment_id = setup_approved_registry()
    manifest = build_approved_evidence_manifest(registry, experiment_id)
    registry.record_event(
        experiment_id, "retired", actor="human_reviewer",
        note="Evidence retired before controlled replay.",
        occurred_at_utc=datetime(2024, 2, 5, tzinfo=timezone.utc),
    )

    with pytest.raises(ValueError, match="approved experiment"):
        authorize_approved_research_execution(registry, manifest)
    registry.close()


def test_gateway_rejects_unsupported_scope():
    registry, experiment_id = setup_approved_registry()
    manifest = build_approved_evidence_manifest(registry, experiment_id)

    with pytest.raises(ValueError, match="unsupported research execution scope"):
        authorize_approved_research_execution(
            registry, manifest, scope="production_wagering"
        )
    registry.close()

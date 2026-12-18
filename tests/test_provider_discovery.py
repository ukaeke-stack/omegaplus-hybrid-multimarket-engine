import json

import pytest

from omegaplus_engine.data.provider_discovery import (
    ProviderCandidate,
    acquisition_review_queue,
    load_provider_candidates,
)


def candidate(**overrides):
    values = {
        "provider_id": "api_football",
        "display_name": "API-Football",
        "category": "commercial_api",
        "website_url": "https://www.api-football.com/",
        "documentation_url": "https://www.api-football.com/documentation",
        "coverage_url": "https://www.api-football.com/coverage",
        "evidence_summary": "Public competition catalogue reviewed.",
        "evidence_checked_at": "2026-12-18",
        "claims": ("Nigeria NPFL is listed; season depth remains unverified.",),
    }
    values.update(overrides)
    return ProviderCandidate(**values)


def test_candidate_defaults_to_unapproved_and_not_acquisition_ready():
    item = candidate()
    assert item.review_status == "candidate"
    assert not item.ready_for_acquisition_review
    assert not item.acquisition_terms_approved
    assert not item.model_training_rights_approved
    assert not item.commercial_rights_approved


def test_approved_candidate_requires_every_review_gate():
    with pytest.raises(ValueError, match="review gate"):
        candidate(review_status="approved")


def test_all_review_gates_are_required_before_approved_state():
    from omegaplus_engine.data.provider_discovery import REVIEW_GATES
    gates = {name: True for name in REVIEW_GATES}
    item = candidate(review_status="approved", **gates)
    assert item.ready_for_acquisition_review


def test_rejects_non_https_evidence_urls():
    with pytest.raises(ValueError, match="HTTPS"):
        candidate(coverage_url="http://example.com/coverage")


def test_loader_rejects_duplicate_provider_ids(tmp_path):
    values = [candidate().__dict__] if hasattr(candidate(), "__dict__") else None
    if values is None:
        from dataclasses import asdict
        values = [asdict(candidate()), asdict(candidate())]
    path = tmp_path / "providers.json"
    path.write_text(json.dumps(values), encoding="utf-8")
    with pytest.raises(ValueError, match="duplicate provider_id"):
        load_provider_candidates(path)


def test_review_queue_excludes_rejected_and_sorts_candidates():
    items = [
        candidate(provider_id="z_provider"),
        candidate(provider_id="a_provider", review_status="under_review"),
        candidate(provider_id="x_rejected", review_status="rejected"),
    ]
    assert [item.provider_id for item in acquisition_review_queue(items)] == [
        "a_provider", "z_provider"
    ]


def test_catalog_loads_only_unapproved_candidates():
    from pathlib import Path
    catalog = Path(__file__).parents[1] / "data" / "provider_candidates.json"
    loaded = load_provider_candidates(catalog)
    assert len(loaded) >= 5
    assert all(item.review_status == "candidate" for item in loaded.values())
    assert all(not item.ready_for_acquisition_review for item in loaded.values())

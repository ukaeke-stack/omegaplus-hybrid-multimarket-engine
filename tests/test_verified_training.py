from datetime import date, datetime, timezone

import pytest

from omegaplus_engine.data.schema_v2 import CanonicalMatchV2, canonical_v2_sha256
from omegaplus_engine.data.verified_dataset import VerifiedDatasetSnapshot
from omegaplus_engine.data.persistent_snapshot import persist_verified_snapshot
from omegaplus_engine.models.verified_training import (
    train_decayed_poisson_or_dixon_coles_from_verified_artifact,
    train_expected_goals_from_verified_artifact,
)


def _artifact(path):
    rows = []
    for i, (hg, ag) in enumerate(((2, 1), (1, 0), (0, 2), (3, 1), (1, 2), (2, 2)), 1):
        kickoff = datetime(2025, 1, i, 15, tzinfo=timezone.utc)
        rows.append(CanonicalMatchV2(
            match_id=f"match-{i}", competition_id="league-1",
            competition_name="League", country="Test", season="2025",
            round=None, match_date=kickoff.date(), kickoff_utc=kickoff,
            date_precision="timestamp", home_team=f"Home-{i % 3}",
            away_team=f"Away-{i % 3}", home_goals=hg, away_goals=ag,
            source="licensed", retrieved_at_utc=datetime(2025, 2, 1, tzinfo=timezone.utc),
            upstream_source="Provider", upstream_source_url=f"https://example.test/{i}",
            upstream_licence="contract-v1",
        ))
    snap = VerifiedDatasetSnapshot(
        schema_version="verified-training-snapshot-v1",
        created_at_utc="2025-02-01T00:00:00Z", records=tuple(rows),
        record_count=len(rows), source_ids=("licensed",),
        content_sha256=canonical_v2_sha256(rows),
        reconciliation_reference_source="official",
        reconciliation_sources=("official", "licensed"),
    )
    persist_verified_snapshot(snap, path, approval_references={"licensed": "approval-doc-v3"})


def test_expected_goals_training_requires_verified_artifact(tmp_path):
    path = tmp_path / "data.json"
    _artifact(path)
    run = train_expected_goals_from_verified_artifact(
        path, fit_cutoff_utc=datetime(2025, 1, 20, tzinfo=timezone.utc)
    )
    assert run.model.training_rows == 6
    assert run.provenance.dataset_record_count == 6
    assert run.provenance.dataset_sha256


def test_poisson_training_retains_dataset_provenance(tmp_path):
    path = tmp_path / "data.json"
    _artifact(path)
    run = train_decayed_poisson_or_dixon_coles_from_verified_artifact(
        path, fit_cutoff_utc=datetime(2025, 1, 20, tzinfo=timezone.utc),
        half_life_days=60, rho=-0.05,
    )
    assert run.model.training_rows == 6
    assert run.provenance.model_family == "dixon_coles_decay"
    assert run.provenance.source_approval_references == (("licensed", "approval-doc-v3"),)


def test_corrupt_artifact_cannot_train(tmp_path):
    path = tmp_path / "corrupt.json"
    path.write_text('{"artifact_version":"bad"}', encoding="utf-8")
    with pytest.raises(ValueError):
        train_expected_goals_from_verified_artifact(
            path, fit_cutoff_utc=datetime(2025, 1, 20, tzinfo=timezone.utc)
        )


def test_fit_cutoff_is_required_and_timezone_aware(tmp_path):
    path = tmp_path / "data.json"
    _artifact(path)
    with pytest.raises(ValueError, match="timezone-aware"):
        train_expected_goals_from_verified_artifact(
            path, fit_cutoff_utc=datetime(2025, 1, 20)
        )

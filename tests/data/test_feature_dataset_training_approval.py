from datetime import date, datetime, timezone

import pytest

from omegaplus_engine.data.feature_dataset import build_approved_v2_feature_dataset
from omegaplus_engine.data.schema_v2 import CanonicalMatchV2
from omegaplus_engine.data.source_registry import DataSource


def record(source="world_football_database_v1"):
    return CanonicalMatchV2(
        match_id="match-1", competition_id="league-1",
        competition_name="Example League", country="Example", season="2025",
        round=None, match_date=date(2025, 8, 1),
        kickoff_utc=datetime(2025, 8, 1, 15, tzinfo=timezone.utc),
        date_precision="timestamp", home_team="Home", away_team="Away",
        home_goals=2, away_goals=1, source=source,
        retrieved_at_utc=datetime(2026, 1, 1, tzinfo=timezone.utc),
        upstream_source="upstream-provider",
        upstream_source_url="https://example.org/match",
        upstream_licence="CC BY 4.0",
    )


def approved_source(source_id="world_football_database_v1", **overrides):
    values = {
        "source_id": source_id,
        "provider_name": "World Football Database",
        "source_type": "public_dataset",
        "enabled": True,
        "training_approved": True,
    }
    values.update(overrides)
    return DataSource(**values)


def test_approved_training_source_can_build_dataset():
    result = build_approved_v2_feature_dataset(
        [record()],
        source_registry={"world_football_database_v1": approved_source()},
    )
    assert result.input_rows == 1
    assert result.timestamped_rows == 1


def test_disabled_source_is_rejected_even_if_training_flag_is_true():
    with pytest.raises(PermissionError, match="is disabled"):
        build_approved_v2_feature_dataset(
            [record()],
            source_registry={
                "world_football_database_v1": approved_source(enabled=False)
            },
        )


def test_missing_training_approval_is_rejected():
    with pytest.raises(PermissionError, match="not approved for model training"):
        build_approved_v2_feature_dataset(
            [record()],
            source_registry={
                "world_football_database_v1": DataSource(
                    source_id="world_football_database_v1",
                    provider_name="World Football Database",
                    source_type="public_dataset",
                    enabled=True,
                )
            },
        )


def test_every_dataset_source_must_be_registered_and_approved():
    with pytest.raises(PermissionError, match="missing from the source registry"):
        build_approved_v2_feature_dataset(
            [record(), record("unregistered-source")],
            source_registry={"world_football_database_v1": approved_source()},
        )


def test_registry_key_must_match_source_identity():
    with pytest.raises(ValueError, match="matching DataSource"):
        build_approved_v2_feature_dataset(
            [record()],
            source_registry={
                "world_football_database_v1": approved_source("different-source")
            },
        )

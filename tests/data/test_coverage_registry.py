from dataclasses import replace

import pytest

from omegaplus_engine.data.competition_inventory import Competition
from omegaplus_engine.data.source_coverage import SourceCoverage
from omegaplus_engine.data.coverage_registry import validate_source_competition_links


def competition(**overrides):
    values = {
        "competition_id": "england-premier-league",
        "name": "Premier League",
        "priority": "P2",
        "competition_type": "domestic_league",
        "region": "Europe",
        "country": "England",
        "source_ids": ("openfootball_world",),
    }
    values.update(overrides)
    return Competition(**values)


def source(**overrides):
    values = {
        "source_id": "openfootball_world",
        "coverage_state": "candidate_unverified",
        "rights_state": "unknown",
        "competition_ids": ("england-premier-league",),
    }
    values.update(overrides)
    return SourceCoverage(**values)


def test_accepts_bidirectionally_consistent_links():
    result = validate_source_competition_links(
        {"england-premier-league": competition()},
        {"openfootball_world": source()},
    )
    assert result == {
        "competition_count": 1,
        "source_count": 1,
        "declared_source_competition_links": 1,
    }


def test_rejects_competition_reference_to_unknown_source():
    with pytest.raises(ValueError, match="unknown source"):
        validate_source_competition_links(
            {"england-premier-league": competition(source_ids=("missing",))},
            {"openfootball_world": source(competition_ids=())},
        )


def test_rejects_source_mapping_missing_from_competition_inventory():
    with pytest.raises(ValueError, match="link mismatch"):
        validate_source_competition_links(
            {"england-premier-league": competition(source_ids=())},
            {"openfootball_world": source()},
        )


def test_rejects_competition_mapping_missing_from_source_registry():
    with pytest.raises(ValueError, match="link mismatch"):
        validate_source_competition_links(
            {"england-premier-league": competition()},
            {"openfootball_world": source(competition_ids=())},
        )


def test_rejects_registry_key_identity_mismatch():
    with pytest.raises(ValueError, match="does not match"):
        validate_source_competition_links(
            {"wrong-key": competition()},
            {"openfootball_world": source()},
        )


def test_rights_state_does_not_imply_or_change_coverage():
    restricted = source(rights_state="research_only_permission_required")
    result = validate_source_competition_links(
        {"england-premier-league": competition()},
        {"openfootball_world": restricted},
    )
    assert result["declared_source_competition_links"] == 1

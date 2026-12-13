from pathlib import Path

import pytest

from omegaplus_engine.data.competition_identity import (
    CompetitionAlias,
    CompetitionIdentityCrosswalk,
    normalize_competition_name,
)


def crosswalk():
    return CompetitionIdentityCrosswalk([
        CompetitionAlias("provider-a", "Premier League", "England", "eng-1", "English Premier League"),
        CompetitionAlias("provider-b", "English PL", "England", "eng-1", "English Premier League"),
        CompetitionAlias("provider-a", "Premier League", "Nigeria", "nga-1", "Nigeria Premier League"),
    ])


def test_provider_aliases_resolve_to_same_canonical_competition():
    mapping = crosswalk()
    first = mapping.resolve("provider-a", "Premier League", "England")
    second = mapping.resolve("provider-b", "English PL", "England")
    assert first.canonical_competition_id == second.canonical_competition_id == "eng-1"


def test_country_prevents_same_label_cross_country_collision():
    result = crosswalk().resolve("provider-a", "Premier League", "Nigeria")
    assert result.canonical_competition_id == "nga-1"


def test_unknown_provider_alias_is_unresolved_not_guessed():
    result = crosswalk().resolve("provider-a", "Premier League 2", "England")
    assert result.status == "unresolved"
    assert result.canonical_competition_id is None


def test_unknown_country_is_unresolved():
    result = crosswalk().resolve("provider-a", "Premier League", "Unknown")
    assert result.status == "unresolved"


def test_normalization_only_handles_typography_and_whitespace():
    assert normalize_competition_name("  PREMIER—LEAGUE ") == "premier league"


def test_conflicting_alias_is_rejected():
    with pytest.raises(ValueError, match="conflicting"):
        CompetitionIdentityCrosswalk([
            CompetitionAlias("p", "League", "England", "one", "League One"),
            CompetitionAlias("P", "league", "ENGLAND", "two", "League Two"),
        ])


def test_duplicate_alias_is_rejected_even_if_target_is_same():
    with pytest.raises(ValueError, match="duplicate"):
        CompetitionIdentityCrosswalk([
            CompetitionAlias("p", "League", "England", "one", "League One"),
            CompetitionAlias("p", "league", "England", "one", "League One"),
        ])


def test_csv_schema_and_round_trip(tmp_path: Path):
    path = tmp_path / "aliases.csv"
    path.write_text(
        "provider,alias,country,canonical_competition_id,canonical_name\n"
        "p,League,England,eng-1,English League\n",
        encoding="utf-8",
    )
    result = CompetitionIdentityCrosswalk.from_csv(path).resolve(
        "p", "League", "England"
    )
    assert result.status == "matched"
    assert result.canonical_name == "English League"


def test_invalid_csv_header_is_rejected(tmp_path: Path):
    path = tmp_path / "aliases.csv"
    path.write_text("provider,alias,canonical_competition_id\np,League,eng-1\n")
    with pytest.raises(ValueError, match="header"):
        CompetitionIdentityCrosswalk.from_csv(path)

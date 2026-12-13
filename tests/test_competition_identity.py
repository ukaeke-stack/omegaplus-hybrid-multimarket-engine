import pytest

from omegaplus_engine.data.competition_identity import (
    CompetitionAlias,
    CompetitionIdentityCrosswalk,
)


def crosswalk():
    return CompetitionIdentityCrosswalk([
        CompetitionAlias("provider-a", "Premier League", "eng-1", "English Premier League"),
        CompetitionAlias("provider-b", "English PL", "eng-1", "English Premier League"),
    ])


def test_provider_labels_resolve_to_same_canonical_competition():
    registry = crosswalk()
    a = registry.resolve("provider-a", "PREMIER LEAGUE")
    b = registry.resolve("provider-b", "English PL")
    assert a.status == b.status == "matched"
    assert a.canonical_competition_id == b.canonical_competition_id == "eng-1"


def test_unknown_competition_is_not_guessed():
    result = crosswalk().resolve("provider-a", "Premier Division")
    assert result.status == "unresolved"
    assert result.canonical_competition_id is None


def test_conflicting_alias_is_rejected():
    with pytest.raises(ValueError, match="conflicting aliases"):
        CompetitionIdentityCrosswalk([
            CompetitionAlias("provider-a", "Premier League", "eng-1", "English Premier League"),
            CompetitionAlias("PROVIDER-A", " premier-league ", "eng-2", "Other League"),
        ])


def test_duplicate_alias_is_rejected_even_if_target_is_same():
    with pytest.raises(ValueError, match="duplicate alias"):
        CompetitionIdentityCrosswalk([
            CompetitionAlias("provider-a", "Premier League", "eng-1", "English Premier League"),
            CompetitionAlias("provider-a", "PREMIER LEAGUE", "eng-1", "English Premier League"),
        ])


def test_empty_provider_or_alias_is_rejected():
    with pytest.raises(ValueError):
        crosswalk().resolve("", "Premier League")
    with pytest.raises(ValueError):
        crosswalk().resolve("provider-a", " ")

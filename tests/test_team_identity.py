import pytest

from omegaplus_engine.data.team_identity import TeamAlias, TeamIdentityCrosswalk, normalize_team_name


def test_normalization_handles_case_punctuation_and_whitespace():
    assert normalize_team_name("  FC.  Example—Town ") == "fc example town"


def test_resolves_only_explicit_provider_aliases():
    crosswalk = TeamIdentityCrosswalk([
        TeamAlias("provider-a", "Man Utd", "team-1", "Manchester United"),
    ])
    result = crosswalk.resolve("PROVIDER-A", " MAN-UTD ")
    assert result.status == "matched"
    assert result.canonical_team_id == "team-1"
    assert result.canonical_name == "Manchester United"
    assert crosswalk.resolve("provider-b", "Man Utd").status == "unresolved"
    assert crosswalk.resolve("provider-a", "Manchester United").status == "unresolved"


def test_conflicting_normalized_aliases_fail_closed():
    with pytest.raises(ValueError, match="conflicting aliases"):
        TeamIdentityCrosswalk([
            TeamAlias("provider-a", "FC Example", "team-1", "Example FC"),
            TeamAlias("PROVIDER-A", "fc-example", "team-2", "Different Club"),
        ])


def test_duplicate_alias_fails_even_when_target_is_same():
    with pytest.raises(ValueError, match="duplicate alias"):
        TeamIdentityCrosswalk([
            TeamAlias("provider-a", "Example FC", "team-1", "Example FC"),
            TeamAlias("provider-a", "example fc", "team-1", "Example FC"),
        ])


def test_empty_names_are_rejected():
    with pytest.raises(ValueError, match="non-empty"):
        normalize_team_name("  ")

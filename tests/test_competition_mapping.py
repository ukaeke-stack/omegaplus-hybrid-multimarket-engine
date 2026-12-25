import pytest

from omegaplus_engine.data.competition_mapping import CompetitionMapping


def test_resolves_explicit_global_and_provider_scoped_aliases():
    mapping = CompetitionMapping({"English Premier League": "EPL"})
    mapping.add("Premier League", "EPL", provider="feed-a")
    assert mapping.resolve("English Premier League", provider="other") == "EPL"
    assert mapping.resolve("Premier League", provider="feed-a") == "EPL"
    assert mapping.resolve("Premier League", provider="other") == "Premier League"


def test_rejects_alias_collision_after_normalization():
    mapping = CompetitionMapping({"EFL Cup": "League Cup"})
    with pytest.raises(ValueError, match="already maps"):
        mapping.add("E.F.L. Cup", "FA Cup")


def test_rejects_empty_names_and_provider_scope():
    mapping = CompetitionMapping()
    with pytest.raises(ValueError, match="non-empty"):
        mapping.add(" ", "EPL")
    with pytest.raises(ValueError, match="provider scope"):
        mapping.add("PL", "EPL", provider=" ")


@pytest.mark.parametrize("provider", ["", "   ", 7, None])
def test_invalid_provider_scope_is_rejected(provider):
    mapping = CompetitionMapping()
    if provider is None:
        # None is the supported global scope.
        mapping.add("League A", "Canonical League", provider=provider)
    else:
        with pytest.raises(ValueError, match="provider scope"):
            mapping.add("League A", "Canonical League", provider=provider)


def test_provider_scope_is_case_insensitive():
    mapping = CompetitionMapping()
    mapping.add("League A", "Canonical League", provider="Provider-X")
    assert mapping.resolve("League A", provider="provider-x") == "Canonical League"


@pytest.mark.parametrize("name", ["!!!", "---", "..."])
def test_punctuation_only_competition_names_are_rejected(name):
    mapping = CompetitionMapping()
    with pytest.raises(ValueError, match="letter or digit"):
        mapping.add(name, "Canonical League")
    with pytest.raises(ValueError, match="letter or digit"):
        mapping.resolve(name)

def test_provider_scope_matching_is_case_and_outer_whitespace_insensitive():
    mapping = CompetitionMapping()
    mapping.add("Premier League", "English Premier League", provider=" Feed-A ")
    assert mapping.resolve("Premier League", provider="feed-a") == "English Premier League"


def test_provider_scoped_alias_falls_back_to_global_alias_for_other_provider():
    mapping = CompetitionMapping()
    mapping.add("Premier League", "Global Premier League")
    mapping.add("Premier League", "Provider Premier League", provider="feed-a")
    assert mapping.resolve("Premier League", provider="feed-a") == "Provider Premier League"
    assert mapping.resolve("Premier League", provider="feed-b") == "Global Premier League"

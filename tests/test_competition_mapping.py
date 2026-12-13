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

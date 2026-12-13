import pytest

from omegaplus_engine.data.team_mapping import TeamMapping


def test_resolves_reviewed_aliases_and_preserves_unknown_names():
    mapping = TeamMapping({"Man Utd": "Manchester United"})
    assert mapping.resolve(" MAN   UTD ") == "Manchester United"
    assert mapping.resolve("New Club") == "New Club"
    assert mapping.unresolved({"Man Utd", "New Club"}) == ("New Club",)


def test_rejects_alias_collision():
    mapping = TeamMapping({"PSG": "Paris Saint-Germain"})
    with pytest.raises(ValueError, match="already maps"):
        mapping.add(" psg ", "Paris FC")
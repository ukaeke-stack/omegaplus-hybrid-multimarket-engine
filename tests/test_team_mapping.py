import pytest

from omegaplus_engine.data.team_mapping import TeamMapping


def test_resolves_reviewed_aliases_and_preserves_unknown_names():
    mapping = TeamMapping({"Man Utd": "Manchester United"})
    assert mapping.resolve(" MAN   UTD ") == "Manchester United"
    assert mapping.resolve("New Club") == "New Club"
    assert mapping.unresolved({"Man Utd", "New Club"}) == ("New Club",)


def test_rejects_alias_collision_after_normalization():
    mapping = TeamMapping({"PSG": "Paris Saint-Germain"})
    with pytest.raises(ValueError, match="already maps"):
        mapping.add(" p.s.g. ", "Paris FC")


def test_provider_and_competition_scopes_prevent_false_merges():
    mapping = TeamMapping()
    mapping.add("United", "Manchester United", provider="provider-a")
    mapping.add("United", "Newcastle United", provider="provider-b")
    mapping.add("United", "Leeds United", competition="lower-league")
    assert mapping.resolve("United", provider="provider-a") == "Manchester United"
    assert mapping.resolve("United", provider="provider-b") == "Newcastle United"
    assert mapping.resolve("United", competition="lower-league") == "Leeds United"
    assert mapping.resolve("United", provider="unknown") == "United"


def test_more_specific_scope_wins_and_conflicting_equal_scope_is_rejected():
    mapping = TeamMapping()
    mapping.add("City", "Global City")
    mapping.add("City", "Provider City", provider="feed")
    assert mapping.resolve("City", provider="feed") == "Provider City"
    mapping.add("City", "Competition City", competition="cup")
    with pytest.raises(ValueError, match="ambiguous team alias"):
        mapping.resolve("City", provider="feed", competition="cup")


def test_rejects_empty_names_and_scopes():
    mapping = TeamMapping()
    with pytest.raises(ValueError, match="non-empty"):
        mapping.add(" ", "Canonical")
    with pytest.raises(ValueError, match="provider scope"):
        mapping.add("Alias", "Canonical", provider=" ")


@pytest.mark.parametrize("scope", [7, "", "   "])
@pytest.mark.parametrize("field", ["provider", "competition"])
def test_non_string_or_blank_scope_values_fail_closed(scope, field):
    mapping = TeamMapping()
    with pytest.raises(ValueError, match=f"{field} scope"):
        mapping.add("Alias", "Canonical", **{field: scope})
    with pytest.raises(ValueError, match=f"{field} scope"):
        mapping.resolve("Alias", **{field: scope})


@pytest.mark.parametrize("name", ["!!!", "---", "..."])
def test_punctuation_only_team_names_are_rejected(name):
    mapping = TeamMapping()
    with pytest.raises(ValueError, match="letter or digit"):
        mapping.add(name, "Canonical Club")
    with pytest.raises(ValueError, match="letter or digit"):
        mapping.resolve(name)

def test_scope_matching_is_case_and_outer_whitespace_insensitive():
    mapping = TeamMapping()
    mapping.add("United", "Provider United", provider=" Provider-A ", competition=" Premier Cup ")
    assert mapping.resolve(
        "United", provider="provider-a", competition="premier cup"
    ) == "Provider United"


def test_provider_only_and_competition_only_equal_specificity_conflict():
    mapping = TeamMapping()
    mapping.add("City", "Provider City", provider="feed-a")
    mapping.add("City", "Cup City", competition="national-cup")
    with pytest.raises(ValueError, match="ambiguous team alias"):
        mapping.resolve("City", provider="feed-a", competition="national-cup")


def test_unrelated_provider_does_not_receive_provider_scoped_alias():
    mapping = TeamMapping()
    mapping.add("United", "Provider United", provider="feed-a")
    assert mapping.resolve("United", provider="feed-b") == "United"

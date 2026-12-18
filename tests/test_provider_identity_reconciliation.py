from omegaplus_engine.markets.provider_identity_reconciliation import (
    suggest_provider_identity_matches,
)
from omegaplus_engine.markets.provider_sources import ProviderSourceCandidate


def make_candidate(provider_id, name, docs_host, terms_host):
    return ProviderSourceCandidate(
        provider_id=provider_id,
        display_name=name,
        discovery_reference=f"https://directory.example/{provider_id}",
        official_api_documentation=f"https://{docs_host}/docs",
        terms_reference=f"https://{terms_host}/terms",
    )


def test_shared_official_hosts_and_name_similarity_are_review_suggestion_only():
    first = make_candidate("feed-a", "MatchData", "matchdata.example", "matchdata.example")
    second = make_candidate("feed-b", "Match Data", "matchdata.example", "matchdata.example")
    result = suggest_provider_identity_matches((second, first))
    assert len(result) == 1
    assert result[0].left_provider_id == "feed-a"
    assert result[0].right_provider_id == "feed-b"
    assert result[0].classification == "strong_review_candidate"
    assert result[0].requires_human_review is True
    assert result[0].automatic_merge_allowed is False


def test_name_similarity_alone_is_not_a_strong_identity_claim():
    first = make_candidate("feed-a", "Global Football Data", "a.example", "a.example")
    second = make_candidate("feed-b", "Global Football Data", "b.example", "b.example")
    result = suggest_provider_identity_matches((first, second))
    assert len(result) == 1
    assert result[0].classification == "possible_alias_review"
    assert result[0].signals == ("high_display_name_similarity",)


def test_distinct_names_and_official_hosts_do_not_produce_match():
    first = make_candidate("feed-a", "North Stats", "north.example", "north.example")
    second = make_candidate("feed-b", "South Metrics", "south.example", "south.example")
    assert suggest_provider_identity_matches((first, second)) == ()


def test_reconciliation_rejects_duplicate_ids_and_invalid_threshold():
    first = make_candidate("feed-a", "Provider", "a.example", "a.example")
    import pytest
    with pytest.raises(ValueError, match="duplicate provider IDs"):
        suggest_provider_identity_matches((first, first))
    with pytest.raises(ValueError, match="threshold"):
        suggest_provider_identity_matches((first,), name_similarity_threshold=1.2)

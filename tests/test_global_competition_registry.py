from datetime import datetime, timezone

import pytest

from omegaplus_engine.data.global_competition_registry import (
    CompetitionCoverageEvidence,
    CompetitionIdentity,
    GlobalCompetitionRegistry,
    ProviderCompetitionReference,
)


NOW = datetime(2026, 12, 23, 12, tzinfo=timezone.utc)


def provider_ref(provider="api-football", provider_id="39"):
    return ProviderCompetitionReference(provider, provider_id, NOW)


def competition(
    competition_id="football:england:premier-league",
    *,
    sport_id="football",
    references=(),
    coverage=None,
    **changes,
):
    references = tuple(references)
    if coverage is None:
        coverage = CompetitionCoverageEvidence(provider_references=references)
    values = dict(
        competition_id=competition_id,
        sport_id=sport_id,
        name="Premier League",
        competition_type="league",
        scope="domestic",
        country_code="GB",
        country_name="England",
        provider_references=references,
        coverage=coverage,
    )
    values.update(changes)
    return CompetitionIdentity(**values)


def fully_evidenced_coverage(market_ids=("over_2_5",)):
    refs = (provider_ref(),)
    return CompetitionCoverageEvidence(
        provider_references=refs,
        fixtures_available=True,
        results_available=True,
        kickoff_timestamps_verified=True,
        result_availability_timestamps_verified=True,
        rights_review_reference="rights-review-2026-01",
        chronological_validation_reference="walk-forward-report-2026-01",
        validated_market_ids=market_ids,
    )


def test_registry_uses_sport_scoped_canonical_identity():
    registry = GlobalCompetitionRegistry([
        competition("football:league:shared", sport_id="football"),
        competition(
            "basketball:league:shared",
            sport_id="basketball",
            name="Example Basketball League",
            competition_type="league",
            scope="domestic",
            country_code="US",
            country_name="United States",
            provider_references=(),
            coverage=CompetitionCoverageEvidence(),
        ),
    ])
    assert len(registry.list()) == 2
    assert registry.get("football", "football:league:shared").sport_id == "football"


def test_same_display_name_can_exist_in_distinct_countries():
    registry = GlobalCompetitionRegistry([
        competition("football:gb:premier-league"),
        competition(
            "football:ng:premier-league",
            country_code="NG",
            country_name="Nigeria",
        ),
    ])
    assert len(registry.list(sport_id="football")) == 2


def test_provider_crosswalk_is_scoped_to_sport_and_rejects_collisions():
    registry = GlobalCompetitionRegistry([competition(references=(provider_ref(),))])
    assert registry.get_by_provider("football", "api-football", "39").competition_id == (
        "football:england:premier-league"
    )
    with pytest.raises(ValueError, match="already mapped"):
        registry.register(competition(
            "football:england:other-league",
            references=(provider_ref(),),
        ))


def test_same_provider_identifier_can_be_reused_by_another_sport():
    registry = GlobalCompetitionRegistry([
        competition(references=(provider_ref(),)),
        competition(
            "basketball:us:league",
            sport_id="basketball",
            name="Basketball League",
            country_code="US",
            country_name="United States",
            references=(provider_ref(),),
        ),
    ])
    assert registry.get_by_provider("football", "api-football", "39").sport_id == "football"
    assert registry.get_by_provider("basketball", "api-football", "39").sport_id == "basketball"


def test_international_competition_requires_region_not_a_fake_country():
    item = competition(
        "football:caf:champions-league",
        name="CAF Champions League",
        competition_type="continental_cup",
        scope="international",
        country_code=None,
        country_name=None,
        region="Africa",
    )
    assert item.country_code is None
    assert item.region == "Africa"


@pytest.mark.parametrize("changes", [
    {"scope": "domestic", "country_code": None, "country_name": None},
    {"scope": "international", "country_code": "NG", "region": "Africa"},
    {"gender": "unknown"},
    {"age_group": "amateur"},
    {"competition_id": "Premier League"},
])
def test_invalid_competition_identity_fails_closed(changes):
    with pytest.raises(ValueError):
        competition(**changes)


def test_coverage_levels_are_evidence_gated():
    assert competition().coverage_level == "registered"
    discovered = competition(references=(provider_ref(),))
    assert discovered.coverage_level == "discovered"
    tracked_coverage = CompetitionCoverageEvidence(
        provider_references=(provider_ref(),),
        fixtures_available=True,
        results_available=True,
    )
    assert competition(references=(provider_ref(),), coverage=tracked_coverage).coverage_level == "tracked"
    integrated = CompetitionCoverageEvidence(
        provider_references=(provider_ref(),),
        fixtures_available=True,
        results_available=True,
        kickoff_timestamps_verified=True,
        result_availability_timestamps_verified=True,
        rights_review_reference="rights-review",
    )
    assert competition(references=(provider_ref(),), coverage=integrated).coverage_level == "integrated"
    assert competition(
        references=(provider_ref(),), coverage=fully_evidenced_coverage()
    ).coverage_level == "research_eligible"


def test_market_eligibility_requires_competition_validation_and_sport_market_contract():
    registry = GlobalCompetitionRegistry([
        competition(
            references=(provider_ref(),),
            coverage=fully_evidenced_coverage(),
        )
    ])
    assert registry.market_research_eligible(
        "football", "football:england:premier-league", "over_2_5"
    )
    assert not registry.market_research_eligible(
        "football", "football:england:premier-league", "over_1_5"
    )
    assert not registry.market_research_eligible(
        "football", "football:england:premier-league", "asian_handicap"
    )


def test_unvalidated_competition_cannot_become_prediction_eligible():
    registry = GlobalCompetitionRegistry([
        competition(references=(provider_ref(),))
    ])
    assert not registry.market_research_eligible(
        "football", "football:england:premier-league", "over_2_5"
    )


def test_coverage_cannot_claim_market_validation_without_chronological_validation():
    with pytest.raises(ValueError, match="chronological validation"):
        CompetitionCoverageEvidence(validated_market_ids=("over_2_5",))


def test_registry_rejects_unknown_sport_and_duplicate_canonical_identity():
    with pytest.raises(KeyError, match="Unknown sport_id"):
        competition(sport_id="unknown_sport")
    item = competition()
    registry = GlobalCompetitionRegistry([item])
    with pytest.raises(ValueError, match="already registered"):
        registry.register(item)

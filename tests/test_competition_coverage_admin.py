from datetime import datetime, timezone
from dataclasses import replace

from omegaplus_engine.data.competition_registry_store import CompetitionRegistryStore
from omegaplus_engine.data.competition_seasons import CompetitionSeason
from omegaplus_engine.data.global_competition_registry import (
    CompetitionCoverageEvidence,
    CompetitionIdentity,
    ProviderCompetitionReference,
)
from omegaplus_engine.data.competition_coverage_admin import CompetitionCoverageAdminService


def _competition(*, evidence=None):
    refs = (ProviderCompetitionReference("catalogue", "eng-prem", datetime(2026, 1, 1, tzinfo=timezone.utc)),)
    return CompetitionIdentity(
        competition_id="eng.premier",
        sport_id="football",
        name="Premier League",
        competition_type="league",
        scope="domestic",
        country_code="GB",
        country_name="United Kingdom",
        provider_references=refs,
        coverage=evidence or CompetitionCoverageEvidence(provider_references=refs),
    )


def test_admin_snapshot_reports_catalogue_and_season_state_without_readiness_inference():
    store = CompetitionRegistryStore()
    item = _competition()
    store.register(item)
    store.add_season(CompetitionSeason(
        sport_id="football", competition_id=item.competition_id,
        season_id="2026", label="2026/27", status="in_progress",
    ))

    snapshot = CompetitionCoverageAdminService(store).snapshot(sport_id="football")

    assert snapshot["total_competitions"] == 1
    assert snapshot["by_country"] == {"GB": 1}
    row = snapshot["competitions"][0]
    assert row["season_count"] == 1
    assert row["season_status_counts"] == {"in_progress": 1}
    assert row["coverage_level"] == "discovered"
    assert "kickoff_timestamp_evidence_missing" in row["evidence_gaps"]
    assert snapshot["interpretation"] == (
        "catalogue_and_declared_evidence_only_not_fixture_completeness_or_prediction_readiness"
    )
    store.close()


def test_admin_snapshot_filters_and_reports_market_contract_rejection():
    store = CompetitionRegistryStore()
    refs = (ProviderCompetitionReference("catalogue", "eng-prem", datetime(2026, 1, 1, tzinfo=timezone.utc)),)
    evidence = CompetitionCoverageEvidence(
        provider_references=refs,
        fixtures_available=True,
        results_available=True,
        kickoff_timestamps_verified=True,
        result_availability_timestamps_verified=True,
        rights_review_reference="rights-review-1",
        chronological_validation_reference="chronology-1",
        validated_market_ids=("over_2_5",),
    )
    item = _competition(evidence=evidence)
    store.register(item)

    snapshot = CompetitionCoverageAdminService(store).snapshot(
        sport_id="football", country_code="GB", gender="men", age_group="senior"
    )

    assert snapshot["total_competitions"] == 1
    assert snapshot["competitions"][0]["coverage_level"] == "research_eligible"
    assert snapshot["competitions"][0]["market_status"] == [
        {"market_id": "over_2_5", "status": "research_eligible"}
    ]
    assert CompetitionCoverageAdminService(store).snapshot(country_code="NG")["total_competitions"] == 0
    store.close()


def test_admin_service_rejects_incompatible_store_contract():
    try:
        CompetitionCoverageAdminService(object())
    except TypeError as exc:
        assert "list_competitions, count_competitions and list_seasons" in str(exc)
    else:
        raise AssertionError("invalid store must be rejected")


def test_admin_snapshot_aggregates_provider_and_evidence_gaps():
    store = CompetitionRegistryStore()
    item = _competition()
    store.register(item)

    snapshot = CompetitionCoverageAdminService(store).snapshot()

    assert snapshot["by_gender"] == {"men": 1}
    assert snapshot["by_age_group"] == {"senior": 1}
    assert snapshot["by_scope"] == {"domestic": 1}
    assert snapshot["by_competition_type"] == {"league": 1}
    assert snapshot["provider_reference_counts"] == {"catalogue": 1}
    assert snapshot["evidence_gap_counts"] == {
        "fixture_availability_unverified": 1,
        "result_availability_unverified": 1,
        "kickoff_timestamp_evidence_missing": 1,
        "result_availability_timestamp_evidence_missing": 1,
        "rights_review_reference_missing": 1,
        "chronological_validation_missing": 1,
        "validated_market_missing": 1,
    }
    store.close()


def test_admin_snapshot_uses_bounded_pages_and_reports_total_count():
    store = CompetitionRegistryStore()
    first = _competition()
    second_ref = ProviderCompetitionReference("catalogue", "eng-champ", datetime(2026, 1, 1, tzinfo=timezone.utc))
    second = replace(
        first,
        competition_id="eng.championship",
        name="Championship",
        provider_references=(second_ref,),
        coverage=replace(first.coverage, provider_references=(second_ref,)),
    )
    store.register(first)
    store.register(second)
    service = CompetitionCoverageAdminService(store)

    page_one = service.snapshot(limit=1, offset=0)
    page_two = service.snapshot(limit=1, offset=1)

    assert page_one["total_competitions"] == 2
    assert page_one["returned_competitions"] == 1
    assert page_one["page"] == {
        "limit": 1, "offset": 0, "has_more": True,
        "next_offset": 1, "summary_scope": "current_page",
    }
    assert page_two["total_competitions"] == 2
    assert page_two["returned_competitions"] == 1
    assert page_two["page"]["has_more"] is False
    assert page_two["page"]["next_offset"] is None
    assert page_one["competitions"][0]["competition_id"] != page_two["competitions"][0]["competition_id"]
    store.close()


def test_admin_snapshot_rejects_invalid_pagination():
    store = CompetitionRegistryStore()
    service = CompetitionCoverageAdminService(store)
    for kwargs in ({"limit": 0}, {"limit": 501}, {"limit": True}, {"offset": -1}, {"offset": False}):
        try:
            service.snapshot(**kwargs)
        except ValueError:
            pass
        else:
            raise AssertionError(f"invalid pagination accepted: {kwargs}")
    store.close()


def test_admin_snapshot_uses_batched_season_reads(tmp_path):
    store = CompetitionRegistryStore(tmp_path / "batched-seasons.sqlite")
    first = _competition()
    second_ref = ProviderCompetitionReference(
        "catalogue", "eng-champ", datetime(2026, 1, 1, tzinfo=timezone.utc)
    )
    second = replace(
        first,
        competition_id="eng.championship",
        name="Championship",
        provider_references=(second_ref,),
        coverage=replace(first.coverage, provider_references=(second_ref,)),
    )
    store.register(first)
    store.register(second)
    store.add_season(CompetitionSeason(
        "football", first.competition_id, "2026", "Premier League 2026",
        status="in_progress",
    ))
    store.add_season(CompetitionSeason(
        "football", second.competition_id, "2026", "Championship 2026",
        status="completed",
    ))

    def fail_if_per_competition_query(*args, **kwargs):
        raise AssertionError("admin snapshot should use the batched season reader")

    store.list_seasons = fail_if_per_competition_query
    snapshot = CompetitionCoverageAdminService(store).snapshot(limit=500)

    assert {
        row["competition_id"]: row["season_status_counts"]
        for row in snapshot["competitions"]
    } == {
        first.competition_id: {"in_progress": 1},
        second.competition_id: {"completed": 1},
    }
    store.close()

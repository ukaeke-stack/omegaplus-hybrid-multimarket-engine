from datetime import date, datetime, timedelta, timezone

from omegaplus_engine.data.schema_v2 import CanonicalMatchV2
from omegaplus_engine.data.source_reconciliation import reconcile_independent_sources


def record(source, match_id, *, home="Enyimba", away="Rangers",
           goals=(2, 1), kickoff=datetime(2026, 5, 1, 15, tzinfo=timezone.utc),
           competition="npfl"):
    return CanonicalMatchV2(
        match_id=match_id,
        competition_id=competition,
        competition_name="Nigeria Premier Football League",
        country="Nigeria",
        season="2025/26",
        round="Matchday 1",
        match_date=date(2026, 5, 1),
        kickoff_utc=kickoff,
        date_precision="timestamp" if kickoff else "date",
        home_team=home,
        away_team=away,
        home_goals=goals[0],
        away_goals=goals[1],
        source=source,
        retrieved_at_utc=datetime(2026, 5, 2, tzinfo=timezone.utc),
        upstream_source=source,
        upstream_source_url="https://example.com/source",
        upstream_licence="review-required",
    )


def test_matches_cross_provider_ids_by_normalized_fixture_identity():
    rows = [
        record("official", "official-1"),
        record("provider", "provider-xyz", home=" ENYIMBA "),
    ]
    report = reconcile_independent_sources(rows, reference_source="official")
    assert report.matched_fixture_groups == 1
    assert report.is_clean


def test_detects_missing_fixture_in_second_provider():
    rows = [record("official", "o1"), record("official", "o2", home="Kano Pillars"),
            record("provider", "p1")]
    report = reconcile_independent_sources(rows, reference_source="official")
    assert any(item.kind == "missing_fixture" for item in report.discrepancies)


def test_detects_provider_extra_fixture():
    rows = [record("official", "o1"), record("provider", "p1"),
            record("provider", "p2", home="Kano Pillars")]
    report = reconcile_independent_sources(rows, reference_source="official")
    assert any(item.kind == "reference_missing_fixture" for item in report.discrepancies)


def test_detects_score_mismatch():
    rows = [record("official", "o1"), record("provider", "p1", goals=(0, 1))]
    report = reconcile_independent_sources(rows, reference_source="official")
    assert any(item.kind == "score_mismatch" for item in report.discrepancies)


def test_detects_kickoff_mismatch_over_tolerance():
    rows = [
        record("official", "o1"),
        record("provider", "p1", kickoff=datetime(2026, 5, 1, 18, tzinfo=timezone.utc)),
    ]
    report = reconcile_independent_sources(rows, reference_source="official")
    assert any(item.kind == "kickoff_mismatch" for item in report.discrepancies)


def test_detects_duplicate_normalized_keys_within_provider():
    rows = [record("official", "o1"), record("provider", "p1"),
            record("provider", "p2")]
    report = reconcile_independent_sources(rows, reference_source="official")
    assert report.duplicate_source_keys
    assert any(item.kind == "duplicate_fixture" for item in report.discrepancies)


def test_date_only_records_are_not_assigned_invented_kickoffs():
    rows = [
        record("official", "o1", kickoff=None),
        record("provider", "p1", kickoff=datetime(2026, 5, 1, 15, tzinfo=timezone.utc)),
    ]
    report = reconcile_independent_sources(rows, reference_source="official")
    assert report.uncomparable_date_only_groups == 1
    assert not any(item.kind == "kickoff_mismatch" for item in report.discrepancies)


def test_requires_two_sources_and_valid_reference():
    rows = [record("official", "o1")]
    try:
        reconcile_independent_sources(rows, reference_source="official")
    except ValueError as exc:
        assert "at least two" in str(exc)
    else:
        raise AssertionError("expected independent source requirement")

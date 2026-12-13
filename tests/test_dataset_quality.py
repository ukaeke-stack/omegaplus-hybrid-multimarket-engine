from datetime import date, datetime, timezone

from omegaplus_engine.data.competition_identity import CompetitionAlias, CompetitionIdentityCrosswalk
from omegaplus_engine.data.dataset_quality import audit_historical_dataset
from omegaplus_engine.data.schema_v2 import CanonicalMatchV2
from omegaplus_engine.data.team_identity import TeamAlias, TeamIdentityCrosswalk


NOW = datetime(2026, 12, 13, tzinfo=timezone.utc)


def row(match_id, home="Home FC", away="Away FC", *, competition="League", country="England",
        day=date(2025, 8, 1), precision="timestamp"):
    kickoff = datetime(2025, 8, 1, 15, tzinfo=timezone.utc) if precision == "timestamp" else None
    return CanonicalMatchV2(
        match_id, "provider-native-id", competition, country, "2025-26", None,
        day, kickoff, precision, home, away, 1, 0, "provider-import", NOW,
        "Provider X", "https://example.org/data", "CC-BY-4.0",
    )


def teams():
    return TeamIdentityCrosswalk([
        TeamAlias("provider-x", "Home FC", "home", "Home FC"),
        TeamAlias("provider-x", "Away FC", "away", "Away FC"),
    ])


def competitions():
    return CompetitionIdentityCrosswalk([
        CompetitionAlias("provider-x", "League", "England", "eng-1", "League"),
    ])


def audit(rows):
    return audit_historical_dataset(
        rows, provider="provider-x", team_crosswalk=teams(),
        competition_crosswalk=competitions(),
    )


def test_counts_duplicate_ids_and_duplicate_canonical_fixture_identity():
    report = audit([row("same"), row("same")])
    assert report.record_count == 2
    assert report.duplicate_match_id_excess_count == 1
    assert report.duplicate_fixture_identity_excess_count == 1


def test_unresolved_identities_are_counted_and_excluded_from_fixture_duplicates():
    report = audit([
        row("one", home="Unknown FC"),
        row("two", competition="Unknown League"),
    ])
    assert report.unresolved_team_identity_count == 1
    assert report.unresolved_competition_identity_count == 1
    assert report.duplicate_fixture_identity_excess_count == 0


def test_date_precision_and_provenance_distributions_are_reported():
    report = audit([row("one"), row("two", precision="date")])
    assert report.date_only_record_count == 1
    assert report.timestamp_precision_record_count == 1
    assert report.upstream_source_counts == {"Provider X": 2}
    assert report.upstream_licence_counts == {"CC-BY-4.0": 2}
    assert report.source_counts == {"provider-import": 2}


def test_same_teams_on_different_dates_are_not_duplicate_fixtures():
    report = audit([row("one"), row("two", day=date(2025, 8, 2))])
    assert report.duplicate_fixture_identity_excess_count == 0


def test_home_away_order_is_part_of_fixture_identity():
    reverse = row("two", home="Away FC", away="Home FC")
    report = audit([row("one"), reverse])
    assert report.duplicate_fixture_identity_excess_count == 0

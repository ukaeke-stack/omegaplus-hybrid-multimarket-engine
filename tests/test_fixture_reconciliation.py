from dataclasses import replace
from datetime import date, datetime, timezone

from omegaplus_engine.data.competition_identity import (
    CompetitionAlias, CompetitionIdentityCrosswalk,
)
from omegaplus_engine.data.fixture_reconciliation import reconcile_provider_fixtures
from omegaplus_engine.data.schema_v2 import CanonicalMatchV2
from omegaplus_engine.data.season_identity import SeasonAlias, SeasonIdentityCrosswalk
from omegaplus_engine.data.team_identity import TeamAlias, TeamIdentityCrosswalk


def match(match_id, home="Home FC", away="Away FC", *, provider="canonical",
          day=date(2024, 8, 1), kickoff=datetime(2024, 8, 1, 15, tzinfo=timezone.utc),
          competition="league-1", season="2024-25"):
    return CanonicalMatchV2(
        match_id=match_id, competition_id=competition, competition_name="League",
        country="England", season=season, round=None, match_date=day,
        kickoff_utc=kickoff, date_precision="timestamp" if kickoff else "date",
        home_team=home, away_team=away, home_goals=1, away_goals=0,
        source=provider, retrieved_at_utc=datetime(2026, 12, 13, tzinfo=timezone.utc),
        upstream_source="test", upstream_source_url="https://example.org",
        upstream_licence="test-only",
    )


def crosswalk():
    return TeamIdentityCrosswalk([
        TeamAlias("canonical", "Home FC", "home", "Home FC"),
        TeamAlias("canonical", "Away FC", "away", "Away FC"),
        TeamAlias("provider", "H FC", "home", "Home FC"),
        TeamAlias("provider", "A FC", "away", "Away FC"),
    ])


def run(reference, incoming, *, tolerance_minutes=180):
    from datetime import timedelta
    return reconcile_provider_fixtures(
        reference, incoming, provider="provider", canonical_provider="canonical",
        crosswalk=crosswalk(), kickoff_tolerance=timedelta(minutes=tolerance_minutes),
    )


def test_unique_fixture_matches_across_provider_ids():
    result = run([match("canonical-1")], [match("provider-99", "H FC", "A FC", provider="provider")])
    assert result[0].status == "matched"
    assert result[0].canonical_match_id == "canonical-1"


def test_unknown_team_alias_is_not_guessed():
    result = run([match("canonical-1")], [match("provider-1", "Unknown", "A FC")])
    assert result[0].status == "unresolved_team_identity"


def test_duplicate_candidate_is_ambiguous():
    result = run(
        [match("canonical-1"), match("canonical-2")],
        [match("provider-1", "H FC", "A FC")],
    )
    assert result[0].status == "ambiguous"
    assert result[0].candidate_count == 2


def test_home_away_reversal_is_reported_not_matched():
    result = run([match("canonical-1")], [match("provider-1", "A FC", "H FC")])
    assert result[0].status == "home_away_conflict"


def test_kickoff_outside_tolerance_is_conflict():
    later = datetime(2024, 8, 1, 20, tzinfo=timezone.utc)
    result = run(
        [match("canonical-1")],
        [match("provider-1", "H FC", "A FC", kickoff=later)],
        tolerance_minutes=180,
    )
    assert result[0].status == "kickoff_conflict"
    assert result[0].canonical_match_id == "canonical-1"


def test_score_disagreement_is_reported_not_silently_accepted():
    canonical = match("canonical-1")
    incoming = replace(
        match("provider-1", "H FC", "A FC", provider="provider"),
        home_goals=2,
    )
    result = run([canonical], [incoming])
    assert result[0].status == "result_conflict"
    assert result[0].canonical_match_id == "canonical-1"


def test_competition_or_season_mismatch_does_not_match():
    result = run(
        [match("canonical-1")],
        [match("provider-1", "H FC", "A FC", competition="league-2")],
    )
    assert result[0].status == "unmatched"


def test_date_only_fixture_can_match_but_cannot_validate_kickoff():
    result = run(
        [match("canonical-1", kickoff=None)],
        [match("provider-1", "H FC", "A FC", kickoff=None)],
    )
    assert result[0].status == "matched"



def competition_crosswalk():
    return CompetitionIdentityCrosswalk([
        CompetitionAlias("canonical", "League", "league-canonical", "League"),
        CompetitionAlias("provider", "Provider League", "league-canonical", "League"),
    ])


def test_provider_competition_ids_reconcile_through_reviewed_aliases():
    from dataclasses import replace
    canonical = match("canonical-1")
    incoming = replace(
        match("provider-1", "H FC", "A FC", provider="provider"),
        competition_id="provider-specific-88",
        competition_name="Provider League",
    )
    result = reconcile_provider_fixtures(
        [canonical], [incoming], provider="provider",
        canonical_provider="canonical", crosswalk=crosswalk(),
        competition_crosswalk=competition_crosswalk(),
    )
    assert result[0].status == "matched"
    assert result[0].canonical_match_id == "canonical-1"


def test_unknown_competition_alias_is_quarantined():
    from dataclasses import replace
    incoming = replace(
        match("provider-1", "H FC", "A FC", provider="provider"),
        competition_name="Unknown Cup",
    )
    result = reconcile_provider_fixtures(
        [match("canonical-1")], [incoming], provider="provider",
        canonical_provider="canonical", crosswalk=crosswalk(),
        competition_crosswalk=competition_crosswalk(),
    )
    assert result[0].status == "unresolved_competition_identity"
    assert result[0].canonical_match_id is None



def season_crosswalk():
    from datetime import date
    return SeasonIdentityCrosswalk([
        SeasonAlias("canonical", "league-canonical", "2024-25",
                    "league-canonical:2024-25", "2024-25",
                    date(2024, 8, 1), date(2025, 6, 30)),
        SeasonAlias("provider", "league-canonical", "2024/25",
                    "league-canonical:2024-25", "2024-25",
                    date(2024, 8, 1), date(2025, 6, 30)),
    ])


def test_provider_season_labels_reconcile_through_reviewed_aliases():
    from dataclasses import replace
    canonical = replace(match("canonical-1"), competition_name="League")
    incoming = replace(
        match("provider-1", "H FC", "A FC", provider="provider"),
        competition_name="Provider League",
        season="2024/25",
    )
    result = reconcile_provider_fixtures(
        [canonical], [incoming], provider="provider",
        canonical_provider="canonical", crosswalk=crosswalk(),
        competition_crosswalk=competition_crosswalk(),
        season_crosswalk=season_crosswalk(),
    )
    assert result[0].status == "matched"
    assert result[0].canonical_match_id == "canonical-1"


def test_unmapped_or_out_of_window_season_is_quarantined():
    from dataclasses import replace
    incoming = replace(
        match("provider-1", "H FC", "A FC", provider="provider"),
        competition_name="Provider League",
        season="2024/25",
        match_date=date(2025, 7, 1),
        kickoff_utc=datetime(2025, 7, 1, 15, tzinfo=timezone.utc),
    )
    result = reconcile_provider_fixtures(
        [match("canonical-1")], [incoming], provider="provider",
        canonical_provider="canonical", crosswalk=crosswalk(),
        competition_crosswalk=competition_crosswalk(),
        season_crosswalk=season_crosswalk(),
    )
    assert result[0].status == "unresolved_season_identity"
    assert result[0].canonical_match_id is None

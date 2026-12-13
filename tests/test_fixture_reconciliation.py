from datetime import date, datetime, timezone
from omegaplus_engine.data.competition_identity import CompetitionAlias, CompetitionIdentityCrosswalk
from omegaplus_engine.data.fixture_reconciliation import reconcile_provider_fixtures
from omegaplus_engine.data.schema_v2 import CanonicalMatchV2
from omegaplus_engine.data.team_identity import TeamAlias, TeamIdentityCrosswalk

def match(match_id, home="Home FC", away="Away FC", *, provider="canonical",
          day=date(2024, 8, 1), kickoff=datetime(2024, 8, 1, 15, tzinfo=timezone.utc),
          competition="league-1", competition_name="League", country="England", season="2024-25"):
    return CanonicalMatchV2(match_id=match_id, competition_id=competition, competition_name=competition_name,
        country=country, season=season, round=None, match_date=day, kickoff_utc=kickoff,
        date_precision="timestamp" if kickoff else "date", home_team=home, away_team=away,
        home_goals=1, away_goals=0, source=provider,
        retrieved_at_utc=datetime(2026, 12, 13, tzinfo=timezone.utc),
        upstream_source="test", upstream_source_url="https://example.org", upstream_licence="test-only")

def team_crosswalk():
    return TeamIdentityCrosswalk([
        TeamAlias("canonical", "Home FC", "home", "Home FC"), TeamAlias("canonical", "Away FC", "away", "Away FC"),
        TeamAlias("provider", "H FC", "home", "Home FC"), TeamAlias("provider", "A FC", "away", "Away FC")])

def competition_crosswalk():
    return CompetitionIdentityCrosswalk([
        CompetitionAlias("canonical", "League", "England", "canonical-league", "League"),
        CompetitionAlias("provider", "English PL", "England", "canonical-league", "League"),
        CompetitionAlias("provider", "Other League", "England", "other-league", "Other League")])

def run(reference, incoming, *, tolerance_minutes=180):
    from datetime import timedelta
    return reconcile_provider_fixtures(reference, incoming, provider="provider", canonical_provider="canonical",
        crosswalk=team_crosswalk(), competition_crosswalk=competition_crosswalk(),
        kickoff_tolerance=timedelta(minutes=tolerance_minutes))

def test_unique_fixture_matches_across_different_provider_ids_and_labels():
    result=run([match("canonical-1", competition="canonical-source-id")],
        [match("provider-99","H FC","A FC",provider="provider",competition="provider-source-id",competition_name="English PL")])
    assert result[0].status=="matched" and result[0].canonical_match_id=="canonical-1"

def test_unknown_team_alias_is_not_guessed():
    assert run([match("canonical-1")],[match("provider-1","Unknown","A FC",provider="provider",competition_name="English PL")])[0].status=="unresolved_team_identity"

def test_unknown_competition_alias_is_not_guessed():
    assert run([match("canonical-1")],[match("provider-1","H FC","A FC",provider="provider",competition_name="Unknown League")])[0].status=="unresolved_competition_identity"

def test_country_is_part_of_competition_identity():
    assert run([match("canonical-1")],[match("provider-1","H FC","A FC",provider="provider",competition_name="English PL",country="Nigeria")])[0].status=="unresolved_competition_identity"

def test_duplicate_candidate_is_ambiguous():
    result=run([match("canonical-1"),match("canonical-2")],[match("provider-1","H FC","A FC",provider="provider",competition_name="English PL")])[0]
    assert result.status=="ambiguous" and result.candidate_count==2

def test_home_away_reversal_is_reported_not_matched():
    assert run([match("canonical-1")],[match("provider-1","A FC","H FC",provider="provider",competition_name="English PL")])[0].status=="home_away_conflict"

def test_kickoff_outside_tolerance_is_conflict():
    later=datetime(2024,8,1,20,tzinfo=timezone.utc)
    result=run([match("canonical-1")],[match("provider-1","H FC","A FC",provider="provider",competition_name="English PL",kickoff=later)])[0]
    assert result.status=="kickoff_conflict" and result.canonical_match_id=="canonical-1"

def test_competition_or_season_mismatch_does_not_match():
    a=run([match("canonical-1")],[match("provider-1","H FC","A FC",provider="provider",competition_name="Other League")])[0]
    b=run([match("canonical-1")],[match("provider-1","H FC","A FC",provider="provider",competition_name="English PL",season="2023-24")])[0]
    assert a.status=="unmatched" and b.status=="unmatched"

def test_date_only_fixture_can_match_but_cannot_validate_kickoff():
    result=run([match("canonical-1",kickoff=None)],[match("provider-1","H FC","A FC",provider="provider",competition_name="English PL",kickoff=None)])[0]
    assert result.status=="matched"

from datetime import datetime, timedelta, timezone
from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.data.reconciliation import reconcile_provider_records
from omegaplus_engine.data.team_mapping import TeamMapping

BASE = datetime(2024, 8, 10, 15, 0, tzinfo=timezone.utc)
RETRIEVED = BASE + timedelta(days=1)

def match(match_id, source, home="Paris SG", away="Lyon", kickoff=BASE, score=(2, 1), competition="Ligue 1"):
    return MatchRecord(match_id, kickoff, competition, home, away, score[0], score[1], source, RETRIEVED)

def test_same_fixture_different_provider_ids_retained():
    result = reconcile_provider_records([match("provider-a-17", "a")], [match("provider-b-92", "b")])
    assert len(result.matched) == 1
    assert result.matched[0].left.match_id == "provider-a-17"
    assert result.matched[0].right.match_id == "provider-b-92"

def test_distinct_kickoff_dates_do_not_merge():
    result = reconcile_provider_records([match("a1", "a")], [match("b1", "b", kickoff=BASE+timedelta(days=7))])
    assert not result.matched
    assert result.unmatched_left_ids == ("a1",)

def test_home_away_reversal_does_not_merge():
    result = reconcile_provider_records([match("a1", "a")], [match("b1", "b", home="Lyon", away="Paris SG", score=(1,2))])
    assert not result.matched

def test_explicit_kickoff_tolerance():
    result = reconcile_provider_records([match("a1", "a")], [match("b1", "b", kickoff=BASE+timedelta(minutes=10))], kickoff_tolerance=timedelta(minutes=15))
    assert len(result.matched) == 1
    assert result.matched[0].kickoff_delta_seconds == 600

def test_multiple_candidates_are_ambiguous():
    result = reconcile_provider_records([match("a1", "a")], [
        match("b1", "b", kickoff=BASE-timedelta(minutes=2)),
        match("b2", "b", kickoff=BASE+timedelta(minutes=2)),
    ])
    assert result.ambiguous_left_ids == ("a1",)
    assert result.ambiguous_right_ids == ("b1", "b2")
    assert not result.matched

def test_conflicting_scores_flagged_without_overwrite():
    result = reconcile_provider_records([match("a1", "a", score=(2,1))], [match("b1", "b", score=(1,1))])
    assert len(result.matched) == 1
    assert result.matched[0].score_conflict
    assert result.score_conflict_pairs[0].left.home_goals == 2
    assert result.score_conflict_pairs[0].right.home_goals == 1

def test_provider_scoped_aliases():
    aliases = TeamMapping()
    aliases.add("PSG", "Paris Saint-Germain", provider="a")
    aliases.add("Paris SG", "Paris Saint-Germain", provider="b")
    result = reconcile_provider_records([match("a1", "a", home="PSG")], [match("b1", "b", home="Paris SG")], team_mapping=aliases)
    assert len(result.matched) == 1

def test_competition_identity_must_match():
    result = reconcile_provider_records([match("a1", "a", competition="League A")], [match("b1", "b", competition="League B")])
    assert not result.matched

def test_explicit_competition_aliases_reconcile_provider_labels():
    from omegaplus_engine.data.competition_mapping import CompetitionMapping

    competitions = CompetitionMapping()
    competitions.add("Premier League", "EPL", provider="a")
    competitions.add("English Premier League", "EPL", provider="b")
    result = reconcile_provider_records(
        [match("a1", "a", competition="Premier League")],
        [match("b1", "b", competition="English Premier League")],
        competition_mapping=competitions,
    )
    assert len(result.matched) == 1

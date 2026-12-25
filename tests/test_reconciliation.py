from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.data.reconciliation import reconcile_provider_records
from omegaplus_engine.data.team_mapping import TeamMapping

BASE = datetime(2024, 8, 10, 15, 0, tzinfo=timezone.utc)
RETRIEVED = BASE + timedelta(days=1)


def match(match_id, source, home="Paris SG", away="Lyon", kickoff=BASE, score=(2, 1), competition="Ligue 1", season=None):
    retrieved = kickoff + timedelta(days=1)
    return MatchRecord(match_id, kickoff, competition, home, away, score[0], score[1], source, retrieved, season)


def test_same_fixture_different_provider_ids_retained():
    result = reconcile_provider_records([match("provider-a-17", "a")], [match("provider-b-92", "b")])
    assert len(result.matched) == 1
    assert result.matched[0].left.match_id == "provider-a-17"
    assert result.matched[0].right.match_id == "provider-b-92"


def test_distinct_kickoff_dates_do_not_merge():
    result = reconcile_provider_records([match("a1", "a")], [match("b1", "b", kickoff=BASE + timedelta(days=7))])
    assert not result.matched
    assert result.unmatched_left_ids == ("a1",)


def test_home_away_reversal_does_not_merge():
    result = reconcile_provider_records([match("a1", "a")], [match("b1", "b", home="Lyon", away="Paris SG", score=(1, 2))])
    assert not result.matched


def test_explicit_kickoff_tolerance():
    result = reconcile_provider_records([match("a1", "a")], [match("b1", "b", kickoff=BASE + timedelta(minutes=10))], kickoff_tolerance=timedelta(minutes=15))
    assert len(result.matched) == 1
    assert result.matched[0].kickoff_delta_seconds == 600


def test_multiple_candidates_are_ambiguous():
    result = reconcile_provider_records([match("a1", "a")], [
        match("b1", "b", kickoff=BASE - timedelta(minutes=2)),
        match("b2", "b", kickoff=BASE + timedelta(minutes=2)),
    ])
    assert result.ambiguous_left_ids == ("a1",)
    assert result.ambiguous_right_ids == ("b1", "b2")
    assert not result.matched


def test_conflicting_scores_flagged_without_overwrite():
    result = reconcile_provider_records([match("a1", "a", score=(2, 1))], [match("b1", "b", score=(1, 1))])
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


def test_duplicate_provider_ids_fail_closed():
    with pytest.raises(ValueError, match="duplicate match_id"):
        reconcile_provider_records([match("same", "a"), match("same", "a")], [match("other", "b")])


def test_each_side_must_be_one_provider():
    with pytest.raises(ValueError, match="exactly one provider"):
        reconcile_provider_records([match("a1", "a"), match("a2", "other")], [match("b1", "b")])


def test_same_provider_batches_are_rejected():
    with pytest.raises(ValueError, match="different providers"):
        reconcile_provider_records([match("a1", "a")], [match("b1", "A")])


def test_naive_kickoff_is_rejected():
    with pytest.raises(ValueError, match="timezone-aware"):
        reconcile_provider_records([match("a1", "a", kickoff=BASE.replace(tzinfo=None))], [match("b1", "b")])


@pytest.mark.parametrize("tolerance", [None, 15, "15 minutes"])
def test_invalid_tolerance_type_is_rejected(tolerance):
    with pytest.raises(ValueError, match="timedelta"):
        reconcile_provider_records([match("a1", "a")], [match("b1", "b")], kickoff_tolerance=tolerance)


def test_negative_tolerance_is_rejected():
    with pytest.raises(ValueError, match="cannot be negative"):
        reconcile_provider_records([match("a1", "a")], [match("b1", "b")], kickoff_tolerance=timedelta(seconds=-1))


def test_invalid_score_values_are_rejected():
    bad = match("a1", "a")
    bad = MatchRecord(bad.match_id, bad.kickoff_utc, bad.competition, bad.home_team, bad.away_team, True, bad.away_goals, bad.source, bad.retrieved_at_utc)
    with pytest.raises(ValueError, match="non-negative integer"):
        reconcile_provider_records([bad], [match("b1", "b")])



def test_naive_retrieval_timestamp_is_rejected():
    record = match("a1", "a")
    bad = MatchRecord(
        record.match_id, record.kickoff_utc, record.competition,
        record.home_team, record.away_team, record.home_goals,
        record.away_goals, record.source, RETRIEVED.replace(tzinfo=None),
    )
    with pytest.raises(ValueError, match="retrieved_at_utc must be timezone-aware"):
        reconcile_provider_records([bad], [match("b1", "b")])


def test_retrieval_timestamp_before_kickoff_is_rejected():
    record = match("a1", "a")
    bad = MatchRecord(
        record.match_id, record.kickoff_utc, record.competition,
        record.home_team, record.away_team, record.home_goals,
        record.away_goals, record.source, BASE - timedelta(seconds=1),
    )
    with pytest.raises(ValueError, match="cannot precede kickoff_utc"):
        reconcile_provider_records([bad], [match("b1", "b")])


def test_retrieval_timestamp_equal_to_kickoff_is_accepted():
    record = match("a1", "a")
    boundary = MatchRecord(
        record.match_id, record.kickoff_utc, record.competition,
        record.home_team, record.away_team, record.home_goals,
        record.away_goals, record.source, BASE,
    )
    result = reconcile_provider_records([boundary], [match("b1", "b")])
    assert len(result.matched) == 1


def test_many_to_many_candidates_are_all_quarantined():
    left = [match("a1", "a"), match("a2", "a", kickoff=BASE + timedelta(minutes=1))]
    right = [match("b1", "b"), match("b2", "b", kickoff=BASE + timedelta(minutes=1))]
    result = reconcile_provider_records(left, right)
    assert result.ambiguous_left_ids == ("a1", "a2")
    assert result.ambiguous_right_ids == ("b1", "b2")
    assert result.matched == ()
    assert result.unmatched_left_ids == ()
    assert result.unmatched_right_ids == ()


def test_competition_alias_collision_is_rejected_before_matching():
    from omegaplus_engine.data.competition_mapping import CompetitionMapping
    mapping = CompetitionMapping()
    mapping.add("Premier League", "EPL", provider="a")
    with pytest.raises(ValueError, match="already maps"):
        mapping.add("Premier League", "National League", provider="a")


def test_same_teams_and_competition_in_different_seasons_do_not_merge():
    left = match("a-2023", "a", season="2023-24")
    right = match("b-2024", "b", season="2024-25")
    result = reconcile_provider_records([left], [right])
    assert result.matched == ()
    assert result.unmatched_left_ids == ("a-2023",)
    assert result.unmatched_right_ids == ("b-2024",)


def test_known_season_does_not_match_missing_season():
    left = match("a-2023", "a", season="2023-24")
    right = match("b-unknown", "b")
    result = reconcile_provider_records([left], [right])
    assert result.matched == ()


def test_season_separator_variants_normalize_to_same_identity():
    left = match("a-season", "a", season="2023-24")
    right = match("b-season", "b", season="202324")
    result = reconcile_provider_records([left], [right])
    assert len(result.matched) == 1


@pytest.mark.parametrize("season", ["!!!", "---", "..."])
def test_punctuation_only_season_is_rejected_instead_of_collapsing_to_missing(season):
    left = match("a-invalid-season", "a", season=season)
    with pytest.raises(ValueError, match="fixture identity fields"):
        reconcile_provider_records([left], [match("b-missing-season", "b")])


@pytest.mark.parametrize("field", ["competition", "home", "away"])
def test_punctuation_only_fixture_identity_is_rejected(field):
    kwargs = {field: "!!!"}
    left = match("a-invalid", "a", **kwargs)
    expected_message = "competition name" if field == "competition" else "team name"
    with pytest.raises(ValueError, match=expected_message):
        reconcile_provider_records([left], [match("b-invalid", "b", **kwargs)])


def test_missing_season_matches_missing_season_across_provider_batches():
    left = match("a-no-season", "a")
    right = match("b-no-season", "b")
    result = reconcile_provider_records([left], [right])
    assert len(result.matched) == 1


def test_reconciliation_is_independent_of_input_order_for_unique_pairs():
    left = [
        match("a1", "a", home="Club One", away="Club Two"),
        match("a2", "a", home="Club Three", away="Club Four", kickoff=BASE + timedelta(hours=2)),
    ]
    right = [
        match("b2", "b", home="Club Three", away="Club Four", kickoff=BASE + timedelta(hours=2)),
        match("b1", "b", home="Club One", away="Club Two"),
    ]
    first = reconcile_provider_records(left, right)
    second = reconcile_provider_records(list(reversed(left)), list(reversed(right)))
    assert {(p.left.match_id, p.right.match_id) for p in first.matched} == {
        (p.left.match_id, p.right.match_id) for p in second.matched
    }


def test_ambiguous_candidates_do_not_hide_independent_unique_pair():
    left = [
        match("a-ambiguous", "a"),
        match("a-unique", "a", home="Club Three", away="Club Four", kickoff=BASE + timedelta(hours=3)),
    ]
    right = [
        match("b-ambiguous-1", "b", kickoff=BASE - timedelta(minutes=1)),
        match("b-ambiguous-2", "b", kickoff=BASE + timedelta(minutes=1)),
        match("b-unique", "b", home="Club Three", away="Club Four", kickoff=BASE + timedelta(hours=3)),
    ]
    result = reconcile_provider_records(left, right)
    assert result.ambiguous_left_ids == ("a-ambiguous",)
    assert result.ambiguous_right_ids == ("b-ambiguous-1", "b-ambiguous-2")
    assert [(p.left.match_id, p.right.match_id) for p in result.matched] == [
        ("a-unique", "b-unique")
    ]

def test_equivalent_kickoff_instants_with_different_offsets_match_at_zero_tolerance():
    from datetime import timedelta as td, timezone as tz
    left = match("a-offset", "a", kickoff=BASE)
    right_kickoff = BASE.astimezone(tz(td(hours=1)))
    right = match("b-offset", "b", kickoff=right_kickoff)
    result = reconcile_provider_records(
        [left], [right], kickoff_tolerance=td(0)
    )
    assert len(result.matched) == 1
    assert result.matched[0].kickoff_delta_seconds == 0


def test_kickoff_exactly_at_tolerance_boundary_is_included():
    boundary = BASE + timedelta(minutes=15)
    result = reconcile_provider_records(
        [match("a-boundary", "a")],
        [match("b-boundary", "b", kickoff=boundary)],
        kickoff_tolerance=timedelta(minutes=15),
    )
    assert len(result.matched) == 1
    assert result.matched[0].kickoff_delta_seconds == 900


def test_retrieval_timestamp_comparison_uses_absolute_instant_across_offsets():
    from datetime import timedelta as td, timezone as tz
    kickoff = BASE.astimezone(tz(td(hours=2)))
    retrieved_same_instant = BASE.astimezone(tz(td(hours=-5)))
    record = MatchRecord(
        "a-same-instant", kickoff, "Ligue 1", "Paris SG", "Lyon",
        2, 1, "a", retrieved_same_instant,
    )
    result = reconcile_provider_records(
        [record], [match("b-same-instant", "b", kickoff=BASE)]
    )
    assert len(result.matched) == 1

def test_overlapping_candidate_component_quarantines_entire_connected_component():
    # A has two candidates; B has one candidate that is already contested by A.
    # Neither record may escape quarantine through iteration order.
    left = [
        match("a-flexible", "a", kickoff=BASE),
        match("a-constrained", "a", kickoff=BASE + timedelta(minutes=20)),
    ]
    right = [
        match("b-shared", "b", kickoff=BASE + timedelta(minutes=10)),
        match("b-alternate", "b", kickoff=BASE - timedelta(minutes=10)),
    ]
    result = reconcile_provider_records(left, right, kickoff_tolerance=timedelta(minutes=15))
    assert result.matched == ()
    assert result.ambiguous_left_ids == ("a-constrained", "a-flexible")
    assert result.ambiguous_right_ids == ("b-alternate", "b-shared")
    assert result.unmatched_left_ids == ()
    assert result.unmatched_right_ids == ()


def test_overlapping_candidate_component_is_stable_under_all_small_input_permutations():
    from itertools import permutations

    left = [
        match("a-flexible", "a", kickoff=BASE),
        match("a-constrained", "a", kickoff=BASE + timedelta(minutes=20)),
    ]
    right = [
        match("b-shared", "b", kickoff=BASE + timedelta(minutes=10)),
        match("b-alternate", "b", kickoff=BASE - timedelta(minutes=10)),
    ]
    expected = None
    for left_order in permutations(left):
        for right_order in permutations(right):
            result = reconcile_provider_records(
                left_order, right_order, kickoff_tolerance=timedelta(minutes=15)
            )
            observed = (
                result.matched,
                result.ambiguous_left_ids,
                result.ambiguous_right_ids,
                result.unmatched_left_ids,
                result.unmatched_right_ids,
            )
            if expected is None:
                expected = observed
            else:
                assert observed == expected

def test_dst_fallback_fold_is_compared_as_absolute_instant():
    from zoneinfo import ZoneInfo

    local = ZoneInfo("America/New_York")
    first_0130 = datetime(2024, 11, 3, 1, 30, tzinfo=local, fold=0)
    second_0130 = datetime(2024, 11, 3, 1, 30, tzinfo=local, fold=1)
    left = match("a-dst-fold", "a", kickoff=first_0130)
    right = match("b-dst-fold", "b", kickoff=second_0130)
    result = reconcile_provider_records(
        [left], [right], kickoff_tolerance=timedelta(minutes=30)
    )
    assert result.matched == ()
    assert result.unmatched_left_ids == ("a-dst-fold",)
    assert result.unmatched_right_ids == ("b-dst-fold",)


def test_retrieval_before_kickoff_across_dst_fold_is_rejected():
    from zoneinfo import ZoneInfo

    local = ZoneInfo("America/New_York")
    first_0130 = datetime(2024, 11, 3, 1, 30, tzinfo=local, fold=0)
    second_0130 = datetime(2024, 11, 3, 1, 30, tzinfo=local, fold=1)
    bad = MatchRecord(
        "a-dst-retrieval", second_0130, "Ligue 1", "Paris SG", "Lyon",
        2, 1, "a", first_0130,
    )
    with pytest.raises(ValueError, match="cannot precede kickoff_utc"):
        reconcile_provider_records([bad], [match("b-dst-retrieval", "b", kickoff=second_0130)])

@pytest.mark.parametrize(
    ("offset_seconds", "expected_match"),
    [
        (899, True),
        (900, True),
        (901, False),
        (-899, True),
        (-900, True),
        (-901, False),
    ],
)
def test_indexed_kickoff_window_preserves_exact_tolerance_boundary(
    offset_seconds, expected_match
):
    result = reconcile_provider_records(
        [match("a-window", "a")],
        [match(
            "b-window", "b",
            kickoff=BASE + timedelta(seconds=offset_seconds),
        )],
        kickoff_tolerance=timedelta(minutes=15),
    )
    assert bool(result.matched) is expected_match


def test_indexed_kickoff_window_does_not_cross_fixture_identity_groups():
    left = match("a-one", "a", home="Club One", away="Club Two")
    wrong_identity = match(
        "b-wrong", "b", home="Club Three", away="Club Four"
    )
    right = match("b-right", "b", home="Club One", away="Club Two")
    result = reconcile_provider_records([left], [wrong_identity, right])
    assert [(pair.left.match_id, pair.right.match_id) for pair in result.matched] == [
        ("a-one", "b-right")
    ]
    assert result.unmatched_right_ids == ("b-wrong",)


def test_indexed_kickoff_window_retains_all_edges_in_dense_ambiguous_cluster():
    left = [
        match(f"a-{index}", "a", kickoff=BASE + timedelta(seconds=index))
        for index in range(4)
    ]
    right = [
        match(f"b-{index}", "b", kickoff=BASE + timedelta(seconds=index))
        for index in range(4)
    ]
    result = reconcile_provider_records(
        left, right, kickoff_tolerance=timedelta(seconds=10)
    )
    assert result.matched == ()
    assert result.ambiguous_left_ids == tuple(f"a-{i}" for i in range(4))
    assert result.ambiguous_right_ids == tuple(f"b-{i}" for i in range(4))

def test_indexed_kickoff_sort_key_handles_datetime_max_without_overflow():
    extreme = datetime(9999, 12, 31, 23, 59, tzinfo=timezone.utc)
    left = MatchRecord(
        "a-extreme", extreme, "Ligue 1", "Paris SG", "Lyon",
        2, 1, "a", extreme,
    )
    right = MatchRecord(
        "b-extreme", extreme, "Ligue 1", "Paris SG", "Lyon",
        2, 1, "b", extreme,
    )
    result = reconcile_provider_records([left], [right], kickoff_tolerance=timedelta(0))
    assert [(pair.left.match_id, pair.right.match_id) for pair in result.matched] == [
        ("a-extreme", "b-extreme")
    ]

def test_indexed_reconciliation_matches_brute_force_candidate_oracle():
    import random

    rng = random.Random(20261222)
    groups = [
        (f"Competition {i}", f"Home {i}", f"Away {i}", f"202{i}-2{i+1}")
        for i in range(6)
    ]

    def make_batch(prefix, provider, count):
        records = []
        for index in range(count):
            competition, home, away, season = rng.choice(groups)
            absolute_kickoff = BASE + timedelta(minutes=rng.randrange(0, 240))
            offset_minutes = rng.randrange(-12 * 60, 14 * 60 + 1, 30)
            local_zone = timezone(timedelta(minutes=offset_minutes))
            local_kickoff = absolute_kickoff.astimezone(local_zone)
            records.append(match(
                f"{prefix}-{index}", provider, home=home, away=away,
                competition=competition, season=season,
                kickoff=local_kickoff,
            ))
        return records

    left = make_batch("oracle-left", "provider-left", 90)
    right = make_batch("oracle-right", "provider-right", 105)
    tolerance = timedelta(minutes=10)

    def identity(record):
        return (
            record.season,
            record.competition.casefold(),
            record.home_team.casefold(),
            record.away_team.casefold(),
        )

    # Independent O(n*m) oracle: deliberately simple, so it can detect
    # candidate omissions introduced by the indexed implementation.
    edges = {
        i: [
            j for j, right_record in enumerate(right)
            if identity(left_record) == identity(right_record)
            and abs(
                (left_record.kickoff_utc.astimezone(timezone.utc)
                 - right_record.kickoff_utc.astimezone(timezone.utc))
            ) <= tolerance
        ]
        for i, left_record in enumerate(left)
    }
    reverse = {
        j: [i for i, possible in edges.items() if j in possible]
        for j in range(len(right))
    }
    expected_pairs = set()
    expected_ambiguous_left = set()
    expected_ambiguous_right = set()
    for i, possible in edges.items():
        if len(possible) > 1:
            expected_ambiguous_left.add(left[i].match_id)
            expected_ambiguous_right.update(right[j].match_id for j in possible)
        elif len(possible) == 1:
            j = possible[0]
            if len(reverse[j]) > 1:
                expected_ambiguous_left.update(left[k].match_id for k in reverse[j])
                expected_ambiguous_right.add(right[j].match_id)
            else:
                expected_pairs.add((left[i].match_id, right[j].match_id))

    result = reconcile_provider_records(
        left, right, kickoff_tolerance=tolerance
    )
    observed_pairs = {
        (pair.left.match_id, pair.right.match_id) for pair in result.matched
    }
    assert observed_pairs == expected_pairs
    assert set(result.ambiguous_left_ids) == expected_ambiguous_left
    assert set(result.ambiguous_right_ids) == expected_ambiguous_right

    permuted = reconcile_provider_records(
        list(reversed(left)), list(reversed(right)),
        kickoff_tolerance=tolerance,
    )
    assert {
        (pair.left.match_id, pair.right.match_id) for pair in permuted.matched
    } == observed_pairs
    assert permuted.ambiguous_left_ids == result.ambiguous_left_ids
    assert permuted.ambiguous_right_ids == result.ambiguous_right_ids

def test_empty_provider_batches_return_empty_reconciliation():
    result = reconcile_provider_records([], [])
    assert result.matched == ()
    assert result.ambiguous_left_ids == ()
    assert result.ambiguous_right_ids == ()
    assert result.unmatched_left_ids == ()
    assert result.unmatched_right_ids == ()
    assert result.score_conflict_pairs == ()


def test_one_sided_empty_batch_reports_all_records_as_unmatched():
    left_record = match("left-only", "provider-left")
    right_record = match("right-only", "provider-right")

    left_empty = reconcile_provider_records([], [right_record])
    assert left_empty.unmatched_right_ids == ("right-only",)
    assert left_empty.unmatched_left_ids == ()

    right_empty = reconcile_provider_records([left_record], [])
    assert right_empty.unmatched_left_ids == ("left-only",)
    assert right_empty.unmatched_right_ids == ()


def test_reconciliation_accepts_one_shot_iterables_without_reusing_them():
    left = (record for record in [match("generator-left", "provider-left")])
    right = (record for record in [match("generator-right", "provider-right")])
    result = reconcile_provider_records(left, right)
    assert [(pair.left.match_id, pair.right.match_id) for pair in result.matched] == [
        ("generator-left", "generator-right")
    ]



def test_indexed_reconciliation_scales_across_many_isolated_kickoff_windows():
    # A larger sparse fixture batch exercises many independent bisect windows.
    # Every left record has exactly one counterpart despite shuffled right input.
    count = 240
    left = [
        match(
            f"scale-left-{index}", "provider-left",
            kickoff=BASE + timedelta(hours=index * 2),
        )
        for index in range(count)
    ]
    right = [
        match(
            f"scale-right-{index}", "provider-right",
            kickoff=BASE + timedelta(hours=index * 2, seconds=(-1 if index % 2 else 1)),
        )
        for index in reversed(range(count))
    ]
    result = reconcile_provider_records(
        left, right, kickoff_tolerance=timedelta(seconds=2)
    )
    assert len(result.matched) == count
    assert not result.ambiguous_left_ids
    assert not result.ambiguous_right_ids
    assert not result.unmatched_left_ids
    assert not result.unmatched_right_ids
    assert {
        (pair.left.match_id, pair.right.match_id) for pair in result.matched
    } == {
        (f"scale-left-{index}", f"scale-right-{index}")
        for index in range(count)
    }


def test_indexed_reconciliation_quarantines_large_dense_candidate_component():
    count = 48
    left = [
        match(f"dense-left-{index}", "provider-left",
              kickoff=BASE + timedelta(seconds=index))
        for index in range(count)
    ]
    right = [
        match(f"dense-right-{index}", "provider-right",
              kickoff=BASE + timedelta(seconds=index))
        for index in range(count)
    ]
    result = reconcile_provider_records(
        left, right, kickoff_tolerance=timedelta(minutes=1)
    )
    assert result.matched == ()
    assert result.ambiguous_left_ids == tuple(sorted(
        f"dense-left-{index}" for index in range(count)
    ))
    assert result.ambiguous_right_ids == tuple(sorted(
        f"dense-right-{index}" for index in range(count)
    ))
    assert result.unmatched_left_ids == ()
    assert result.unmatched_right_ids == ()


def test_reconciliation_matches_independent_connected_component_oracle():
    """Exercise candidate-graph topologies, not only aggregate edge counts."""
    import random
    from collections import deque

    rng = random.Random(20261223)
    tolerance = timedelta(minutes=7)

    for scenario in range(80):
        left_count = rng.randrange(0, 9)
        right_count = rng.randrange(0, 9)
        left_minutes = [rng.randrange(-20, 21) for _ in range(left_count)]
        right_minutes = [rng.randrange(-20, 21) for _ in range(right_count)]
        left = [
            match(f"graph-{scenario}-L{i}", "provider-left",
                  kickoff=BASE + timedelta(minutes=minute))
            for i, minute in enumerate(left_minutes)
        ]
        right = [
            match(f"graph-{scenario}-R{j}", "provider-right",
                  kickoff=BASE + timedelta(minutes=minute))
            for j, minute in enumerate(right_minutes)
        ]

        # Independent bipartite graph construction and connected-component
        # classification. A one-edge component is a unique pair; every node
        # in a larger component is quarantined, irrespective of local degree.
        adjacency = {("L", i): set() for i in range(left_count)}
        adjacency.update({("R", j): set() for j in range(right_count)})
        for i, lminute in enumerate(left_minutes):
            for j, rminute in enumerate(right_minutes):
                if abs(lminute - rminute) <= 7:
                    adjacency[("L", i)].add(("R", j))
                    adjacency[("R", j)].add(("L", i))

        seen = set()
        expected_pairs = set()
        expected_ambiguous_left = set()
        expected_ambiguous_right = set()
        for node in adjacency:
            if node in seen or not adjacency[node]:
                continue
            component = set()
            queue = deque([node])
            seen.add(node)
            while queue:
                current = queue.popleft()
                component.add(current)
                for neighbor in adjacency[current]:
                    if neighbor not in seen:
                        seen.add(neighbor)
                        queue.append(neighbor)
            left_nodes = {item for side, item in component if side == "L"}
            right_nodes = {item for side, item in component if side == "R"}
            if len(component) == 2 and len(left_nodes) == len(right_nodes) == 1:
                i, = left_nodes
                j, = right_nodes
                expected_pairs.add((left[i].match_id, right[j].match_id))
            else:
                expected_ambiguous_left.update(left[i].match_id for i in left_nodes)
                expected_ambiguous_right.update(right[j].match_id for j in right_nodes)

        result = reconcile_provider_records(left, right, kickoff_tolerance=tolerance)
        observed_pairs = {(pair.left.match_id, pair.right.match_id) for pair in result.matched}
        assert observed_pairs == expected_pairs, f"scenario {scenario}"
        assert set(result.ambiguous_left_ids) == expected_ambiguous_left, f"scenario {scenario}"
        assert set(result.ambiguous_right_ids) == expected_ambiguous_right, f"scenario {scenario}"
        assert set(result.unmatched_left_ids) == {
            record.match_id for i, record in enumerate(left)
            if not adjacency[("L", i)]
        }, f"scenario {scenario}"
        assert set(result.unmatched_right_ids) == {
            record.match_id for j, record in enumerate(right)
            if not adjacency[("R", j)]
        }, f"scenario {scenario}"

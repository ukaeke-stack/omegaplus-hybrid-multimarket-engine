from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.data.event_crosswalk import (
    ProviderEvent,
    build_event_crosswalk,
    normalize_team_name,
)
from omegaplus_engine.data.ingest import MatchRecord


UTC = timezone.utc
KICKOFF = datetime(2025, 8, 1, 15, tzinfo=UTC)
RETRIEVED = datetime(2026, 12, 13, 13, tzinfo=UTC)


def match(match_id="canonical-1", home="Manchester United", away="Arsenal", kickoff=KICKOFF):
    return MatchRecord(
        match_id=match_id,
        kickoff_utc=kickoff,
        competition="Premier League",
        home_team=home,
        away_team=away,
        home_goals=2,
        away_goals=1,
        source="wfd",
        retrieved_at_utc=RETRIEVED,
    )


def event(event_id="provider-1", home="Manchester United", away="Arsenal", kickoff=KICKOFF):
    return ProviderEvent(
        provider_event_id=event_id,
        kickoff_utc=kickoff,
        home_team=home,
        away_team=away,
        source="the-odds-api",
    )


def test_normalize_team_name_handles_accents_and_punctuation():
    assert normalize_team_name("Atlético-Madrid") == "atletico madrid"


def test_crosswalk_maps_exact_team_pair_and_kickoff():
    result = build_event_crosswalk([event()], [match()])

    assert len(result.mapped) == 1
    assert result.mapped[0].provider_event_id == "provider-1"
    assert result.mapped[0].canonical_match_id == "canonical-1"
    assert result.mapped[0].kickoff_delta_seconds == 0
    assert result.unmatched_provider_event_ids == ()


def test_crosswalk_supports_explicit_provider_team_aliases():
    result = build_event_crosswalk(
        [event(home="Man Utd")],
        [match()],
        team_aliases={"Man Utd": "Manchester United"},
    )

    assert result.mapped[0].canonical_match_id == "canonical-1"


def test_crosswalk_rejects_home_away_reversal():
    result = build_event_crosswalk(
        [event(home="Arsenal", away="Manchester United")],
        [match()],
    )

    assert result.mapped == ()
    assert result.unmatched_provider_event_ids == ("provider-1",)


def test_crosswalk_rejects_kickoff_outside_tolerance():
    result = build_event_crosswalk(
        [event(kickoff=KICKOFF + timedelta(hours=1))],
        [match()],
    )

    assert result.unmatched_provider_event_ids == ("provider-1",)


def test_crosswalk_fails_on_ambiguous_canonical_candidates():
    with pytest.raises(ValueError, match="multiple canonical fixtures"):
        build_event_crosswalk(
            [event()],
            [
                match("canonical-1"),
                match("canonical-2"),
            ],
        )


def test_crosswalk_can_require_every_event_to_match():
    with pytest.raises(ValueError, match="without canonical fixture"):
        build_event_crosswalk(
            [event(home="Unknown FC")],
            [match()],
            require_complete=True,
        )


def test_crosswalk_rejects_duplicate_provider_event_ids():
    with pytest.raises(ValueError, match="duplicate provider event"):
        build_event_crosswalk(
            [event(), event()],
            [match()],
        )


def test_crosswalk_rejects_duplicate_canonical_ids():
    with pytest.raises(ValueError, match="canonical match IDs must be unique"):
        build_event_crosswalk(
            [event()],
            [match("duplicate"), match("duplicate")],
        )


def test_crosswalk_remaps_odds_event_ids_to_canonical_fixture_ids():
    from decimal import Decimal

    from omegaplus_engine.data.event_crosswalk import (
        remap_market_quotes_to_canonical_ids,
    )
    from omegaplus_engine.data.market_odds import MarketQuote

    quote = MarketQuote(
        match_id="provider-1",
        source="the-odds-api",
        bookmaker="book-a",
        market="totals",
        selection="Over",
        period="provider_defined",
        line=Decimal("2.5"),
        decimal_odds=Decimal("1.90"),
        quote_phase="snapshot",
        quoted_at_utc=KICKOFF - timedelta(hours=1),
        retrieved_at_utc=RETRIEVED,
    )
    crosswalk = build_event_crosswalk([event()], [match()])

    remapped = remap_market_quotes_to_canonical_ids([quote], crosswalk)

    assert remapped[0].match_id == "canonical-1"
    assert remapped[0].decimal_odds == Decimal("1.90")


def test_odds_remapping_fails_closed_when_event_has_no_crosswalk():
    from decimal import Decimal

    from omegaplus_engine.data.event_crosswalk import (
        remap_market_quotes_to_canonical_ids,
    )
    from omegaplus_engine.data.market_odds import MarketQuote

    quote = MarketQuote(
        match_id="unmapped-event",
        source="the-odds-api",
        bookmaker="book-a",
        market="h2h",
        selection="home",
        period="provider_defined",
        line=None,
        decimal_odds=Decimal("2.0"),
        quote_phase="snapshot",
        quoted_at_utc=KICKOFF - timedelta(hours=1),
        retrieved_at_utc=RETRIEVED,
    )
    crosswalk = build_event_crosswalk([], [match()])

    with pytest.raises(ValueError, match="no canonical fixture mapping"):
        remap_market_quotes_to_canonical_ids([quote], crosswalk)


def test_crosswalk_csv_records_mapped_and_unmatched_events(tmp_path):
    from omegaplus_engine.data.event_crosswalk import write_event_crosswalk_csv

    result = build_event_crosswalk(
        [event(), event(event_id="unmatched", home="Unknown FC")],
        [match()],
    )
    path = write_event_crosswalk_csv(result, tmp_path / "audit" / "crosswalk.csv")
    content = path.read_text(encoding="utf-8")

    assert "mapped,the-odds-api,provider-1,canonical-1" in content
    assert "unmatched,,unmatched" in content


def test_crosswalk_does_not_truncate_kickoff_delta_beyond_tolerance():
    result = build_event_crosswalk(
        [event(kickoff=KICKOFF + timedelta(minutes=15, microseconds=900000))],
        [match()],
    )

    assert result.mapped == ()
    assert result.unmatched_provider_event_ids == ("provider-1",)


def test_crosswalk_accepts_timestamped_canonical_v2_record():
    from datetime import date

    from omegaplus_engine.data.schema_v2 import CanonicalMatchV2

    canonical = CanonicalMatchV2(
        match_id="canonical-v2-1",
        competition_id="eng1",
        competition_name="Premier League",
        country="England",
        season="2025-26",
        round=None,
        match_date=date(2025, 8, 1),
        kickoff_utc=KICKOFF,
        date_precision="timestamp",
        home_team="Manchester United",
        away_team="Arsenal",
        home_goals=2,
        away_goals=1,
        source="world_football_database_v1",
        retrieved_at_utc=RETRIEVED,
        upstream_source="Open source",
        upstream_source_url="https://example.org/match",
        upstream_licence="CC0",
    )

    result = build_event_crosswalk([event()], [canonical])

    assert result.mapped[0].canonical_match_id == "canonical-v2-1"


def test_crosswalk_rejects_date_only_canonical_v2_record():
    from datetime import date

    from omegaplus_engine.data.schema_v2 import CanonicalMatchV2

    canonical = CanonicalMatchV2(
        match_id="date-only-1",
        competition_id="eng1",
        competition_name="Premier League",
        country="England",
        season="2025-26",
        round=None,
        match_date=date(2025, 8, 1),
        kickoff_utc=None,
        date_precision="date",
        home_team="Manchester United",
        away_team="Arsenal",
        home_goals=2,
        away_goals=1,
        source="world_football_database_v1",
        retrieved_at_utc=RETRIEVED,
        upstream_source="Open source",
        upstream_source_url="https://example.org/match",
        upstream_licence="CC0",
    )

    with pytest.raises(ValueError, match="date-only canonical records"):
        build_event_crosswalk([event()], [canonical])

from datetime import date, datetime, timezone

from omegaplus_engine.data.historical_quality_audit import audit_historical_dataset
from omegaplus_engine.data.schema_v2 import CanonicalMatchV2


def match(match_id, *, home="Home FC", away="Away FC", home_goals=2, away_goals=1,
          season="2023-24", precision="date", upstream_source="Test Provider"):
    kickoff = (
        datetime(2024, 1, 1, 15, tzinfo=timezone.utc)
        if precision == "timestamp" else None
    )
    return CanonicalMatchV2(
        match_id=match_id,
        competition_id="eng-prem",
        competition_name="Premier League",
        country="England",
        season=season,
        round=None,
        match_date=date(2024, 1, 1),
        kickoff_utc=kickoff,
        date_precision=precision,
        home_team=home,
        away_team=away,
        home_goals=home_goals,
        away_goals=away_goals,
        source="authorized_fixture",
        retrieved_at_utc=datetime(2026, 12, 15, tzinfo=timezone.utc),
        upstream_source=upstream_source,
        upstream_source_url="https://example.test/data",
        upstream_licence="test-only",
    )


def test_reports_explicit_season_gaps_without_inventing_expected_seasons():
    report = audit_historical_dataset(
        [match("m1")],
        expected_seasons_by_competition={"eng-prem": ["2022-23", "2023-24"]},
    )
    assert report["season_coverage"] == {"eng-prem": ["2023-24"]}
    assert report["missing_expected_seasons"] == [
        {"competition_id": "eng-prem", "season": "2022-23"}
    ]


def test_detects_duplicate_fixture_and_conflicting_scores():
    report = audit_historical_dataset([
        match("m1"),
        match("m2", home_goals=0, away_goals=0),
    ])
    assert len(report["duplicate_fixtures"]) == 1
    assert len(report["conflicting_fixture_results"]) == 1
    assert report["conflicting_fixture_results"][0]["scorelines"] == [[0, 0], [2, 1]]


def test_fixture_key_preserves_home_away_orientation():
    report = audit_historical_dataset([
        match("m1", home="Alpha", away="Beta"),
        match("m2", home="Beta", away="Alpha"),
    ])
    assert report["duplicate_fixtures"] == []


def test_team_variants_are_flagged_but_not_merged():
    report = audit_historical_dataset([
        match("m1", home="North  City"),
        match("m2", home="north city"),
    ])
    assert report["team_spelling_variants"] == [{
        "normalized_key": "north city",
        "observed_spellings": ["North  City", "north city"],
    }]


def test_missing_feature_is_not_confused_with_numeric_zero():
    report = audit_historical_dataset(
        [match("m1"), match("m2")],
        feature_rows_by_match_id={
            "m1": {"shots_on_target": 0, "corners": None},
            "m2": {"shots_on_target": 3, "corners": ""},
        },
    )
    assert report["feature_availability"]["shots_on_target"] == {
        "present": 2, "missing": 0, "numeric_zero": 1
    }
    assert report["feature_availability"]["corners"] == {
        "present": 0, "missing": 2, "numeric_zero": 0
    }


def test_reports_date_only_and_timestamped_rows_separately():
    report = audit_historical_dataset([
        match("m1"),
        match("m2", precision="timestamp"),
    ])
    assert report["date_precision"] == {
        "timestamped_records": 1, "date_only_records": 1
    }


def test_structural_quality_never_grants_training_eligibility():
    report = audit_historical_dataset([match("m1")])
    assert report["quality_gate"]["training_eligible"] is False
    assert "source rights" in report["quality_gate"]["reason"]



def test_source_reconciliation_distinguishes_agreement_disagreement_and_single_source():
    report = audit_historical_dataset([
        match("a1", upstream_source="Provider A"),
        match("b1", upstream_source="Provider B"),
        match("a2", home="Alpha", away="Beta", upstream_source="Provider A"),
        match("b2", home="Alpha", away="Beta", home_goals=0, away_goals=0,
              upstream_source="Provider B"),
        match("c1", home="Gamma", away="Delta", upstream_source="Provider C"),
        match("c2", home="Gamma", away="Delta", upstream_source="Provider C"),
    ])
    reconciliation = report["source_reconciliation"]
    assert reconciliation["independently_corroborated_fixture_count"] == 1
    assert reconciliation["source_disagreement_count"] == 1
    assert reconciliation["single_source_duplicate_fixture_count"] == 1
    assert reconciliation["independently_corroborated_fixtures"][0]["source_ids"] == [
        "Provider A", "Provider B"
    ]
    assert reconciliation["source_disagreements"][0]["source_scorelines"] == {
        "Provider A": [[2, 1]], "Provider B": [[0, 0]]
    }


def test_duplicate_rows_from_same_provider_are_not_independent_corroboration():
    report = audit_historical_dataset([
        match("same-1", upstream_source="Provider A"),
        match("same-2", upstream_source="Provider A"),
    ])
    reconciliation = report["source_reconciliation"]
    assert reconciliation["independently_corroborated_fixture_count"] == 0
    assert reconciliation["single_source_duplicate_fixture_count"] == 1

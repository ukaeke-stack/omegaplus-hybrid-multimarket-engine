from datetime import date, datetime, timezone
import pytest
from omegaplus_engine.data.result_versions import ResultVersion
from omegaplus_engine.data.schema_v2 import CanonicalMatchV2
from omegaplus_engine.models.available_training import fit_available_expected_goals_model

UTC = timezone.utc
CUTOFF = datetime(2025, 9, 1, tzinfo=UTC)

def fixture(mid, day, home, away):
    return CanonicalMatchV2(
        match_id=mid, competition_id="league-1", competition_name="Example League",
        country="Example", season="2025", round=None,
        match_date=date(2025, 8, day),
        kickoff_utc=datetime(2025, 8, day, 15, tzinfo=UTC),
        date_precision="timestamp", home_team=home, away_team=away,
        home_goals=88, away_goals=88, source="provider-a",
        retrieved_at_utc=CUTOFF, upstream_source="provider",
        upstream_source_url="https://example.test/match", upstream_licence="CC0",
    )

def result(mid, day, hg, ag, recorded_at=None):
    return ResultVersion(
        match_id=mid, source="provider-a", source_result_id=f"result-{mid}",
        status="final", home_goals=hg, away_goals=ag,
        recorded_at_utc=recorded_at or datetime(2025, 8, day, 20, tzinfo=UTC),
        source_url="https://example.test/result", licence="CC0",
    )

def training_data():
    rows = [
        fixture("m1", 1, "A FC", "B FC"), fixture("m2", 2, "B FC", "A FC"),
        fixture("m3", 3, "A FC", "C FC"), fixture("m4", 4, "C FC", "B FC"),
        fixture("m5", 5, "B FC", "C FC"),
    ]
    versions = [
        result("m1", 1, 2, 1), result("m2", 2, 0, 2),
        result("m3", 3, 3, 0), result("m4", 4, 1, 2), result("m5", 5, 1, 1),
    ]
    return rows, versions

def test_estimator_is_fitted_through_result_ledger_adapter():
    rows, versions = training_data()
    fitted = fit_available_expected_goals_model(rows, versions, fit_cutoff_utc=CUTOFF)
    assert fitted.model.training_rows == 5
    assert len(fitted.history.records) == 5
    assert fitted.model.predict(home_team="A FC", away_team="B FC",
                                competition="Example League")["training_rows"] == 5

def test_canonical_score_columns_never_override_ledger_scores():
    rows, versions = training_data()
    fitted = fit_available_expected_goals_model(rows, versions, fit_cutoff_utc=CUTOFF)
    assert fitted.model.global_home_goals == pytest.approx(1.4)
    assert fitted.model.global_away_goals == pytest.approx(1.2)

def test_late_result_is_excluded_and_reported():
    rows, versions = training_data()
    versions[-1] = result("m5", 5, 1, 1, recorded_at=datetime(2025, 9, 2, tzinfo=UTC))
    fitted = fit_available_expected_goals_model(rows, versions, fit_cutoff_utc=CUTOFF)
    assert fitted.model.training_rows == 4
    assert fitted.history.missing_or_provisional_excluded == 1
    assert fitted.history.training_as_of_utc == CUTOFF

def test_no_available_rows_fails_without_canonical_score_fallback():
    rows, _ = training_data()
    with pytest.raises(ValueError, match="no historical fixtures"):
        fit_available_expected_goals_model(rows, [], fit_cutoff_utc=CUTOFF)

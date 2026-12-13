from datetime import date, datetime, timezone

import pytest

from omegaplus_engine.data.result_versions import ResultVersion
from omegaplus_engine.data.schema_v2 import CanonicalMatchV2
from omegaplus_engine.validation.over25_pipeline import generate_over25_walk_forward_forecasts
from omegaplus_engine.validation.walk_forward import EvaluationWindow

UTC = timezone.utc
START = datetime(2025, 9, 1, tzinfo=UTC)
END = datetime(2025, 9, 8, tzinfo=UTC)


def fixture(mid, kickoff, home, away, *, precision="timestamp"):
    return CanonicalMatchV2(
        match_id=mid,
        competition_id="league-1",
        competition_name="Example League",
        country="Example",
        season="2025",
        round=None,
        match_date=kickoff.date(),
        kickoff_utc=kickoff if precision == "timestamp" else None,
        date_precision=precision,
        home_team=home,
        away_team=away,
        # Deliberately false values: the pipeline must use ledger scores.
        home_goals=99,
        away_goals=99,
        source="provider-a",
        retrieved_at_utc=datetime(2025, 9, 10, tzinfo=UTC),
        upstream_source="provider",
        upstream_source_url="https://example.test/match",
        upstream_licence="CC0",
    )


def result(mid, kickoff_day, home_goals, away_goals, recorded_at):
    return ResultVersion(
        match_id=mid,
        source="provider-a",
        source_result_id=f"result-{mid}",
        status="final",
        home_goals=home_goals,
        away_goals=away_goals,
        recorded_at_utc=recorded_at,
        source_url="https://example.test/result",
        licence="CC0",
    )


def training_rows():
    rows = []
    versions = []
    scores = [(2, 1), (1, 0), (0, 2), (2, 2), (1, 1)]
    for day, (home_goals, away_goals) in enumerate(scores, start=1):
        kickoff = datetime(2025, 8, day, 15, tzinfo=UTC)
        mid = f"history-{day}"
        rows.append(fixture(mid, kickoff, f"Team {day}", f"Opponent {day}"))
        versions.append(result(
            mid, day, home_goals, away_goals,
            datetime(2025, 8, day, 20, tzinfo=UTC),
        ))
    return rows, versions


def test_generates_window_forecasts_from_only_available_ledger_history():
    rows, versions = training_rows()
    # This result exists in the dataset but was not available at fit time.
    late_kickoff = datetime(2025, 8, 6, 15, tzinfo=UTC)
    rows.append(fixture("late-history", late_kickoff, "Late FC", "Other FC"))
    versions.append(result(
        "late-history", 6, 4, 0, datetime(2025, 9, 2, tzinfo=UTC)
    ))

    target_a = fixture(
        "target-a", datetime(2025, 9, 2, 15, tzinfo=UTC), "Team 1", "Opponent 2"
    )
    target_b = fixture(
        "target-b", datetime(2025, 9, 5, 15, tzinfo=UTC), "Team 3", "Opponent 4"
    )
    outside = fixture(
        "outside", datetime(2025, 9, 9, 15, tzinfo=UTC), "Team 1", "Opponent 4"
    )
    rows.extend([target_a, target_b, outside])

    run = generate_over25_walk_forward_forecasts(
        rows, versions, [EvaluationWindow(START, END)],
        minimum_training_rows=5,
    )

    assert [row.match_id for row in run.forecasts] == ["target-a", "target-b"]
    assert all(row.model_fit_cutoff_utc < START for row in run.forecasts)
    assert all(row.forecast_generated_at_utc == START for row in run.forecasts)
    assert all(0.0 <= row.probability <= 1.0 for row in run.forecasts)
    audit = run.windows[0]
    assert audit.training_rows == 5
    assert audit.unsettled_training_excluded == 1
    assert audit.forecast_count == 2
    assert audit.status == "forecasted"


def test_insufficient_available_history_fails_closed_without_forecasts():
    rows, versions = training_rows()
    late_versions = [
        result(
            f"history-{day}", day, 1, 1,
            datetime(2025, 9, 2, tzinfo=UTC),
        )
        for day in range(1, 6)
    ]
    rows.append(fixture(
        "target", datetime(2025, 9, 3, 15, tzinfo=UTC), "Team 1", "Opponent 1"
    ))
    run = generate_over25_walk_forward_forecasts(
        rows, late_versions, [EvaluationWindow(START, END)],
        minimum_training_rows=5,
    )
    assert run.forecasts == ()
    assert run.windows[0].status == "insufficient_training_history"
    assert run.windows[0].training_rows == 0


def test_rejects_overlapping_evaluation_windows():
    rows, versions = training_rows()
    with pytest.raises(ValueError, match="must not overlap"):
        generate_over25_walk_forward_forecasts(
            rows, versions,
            [
                EvaluationWindow(START, END),
                EvaluationWindow(datetime(2025, 9, 7, tzinfo=UTC),
                                 datetime(2025, 9, 12, tzinfo=UTC)),
            ],
        )

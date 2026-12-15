import pytest

from datetime import datetime, timedelta, timezone

from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.data.result_availability_evidence import ResultAvailabilityEvidence
from omegaplus_engine.validation.expected_goals_benchmark import benchmark_expected_goals_models

UTC = timezone.utc
START = datetime(2026, 1, 1, tzinfo=UTC)


def synthetic_history(count=48):
    teams = ["A", "B", "C", "D"]
    rows = []
    for index in range(count):
        kickoff = START + timedelta(days=index)
        home = teams[index % 4]
        away = teams[(index + 1) % 4]
        rows.append(MatchRecord(
            f"m{index}", kickoff, "League", home, away,
            2 if home in {"A", "B"} else 1,
            1 if away in {"A", "B"} else 0,
            "synthetic-benchmark-test", kickoff + timedelta(hours=3), kickoff + timedelta(hours=3),
            (f"evidence-{index}",),
        ))
    return rows


def synthetic_evidence(rows):
    records = []
    for row in rows:
        if row.result_available_at_utc is None:
            continue
        for evidence_id in row.result_availability_evidence_ids:
            records.append(ResultAvailabilityEvidence(
                evidence_id=evidence_id,
                match_id=row.match_id,
                source_name="Synthetic adjudicated benchmark fixture",
                canonical_url=f"https://example.org/matches/{row.match_id}",
                observed_at_utc=row.result_available_at_utc,
                timestamp_kind="exact_publication",
                retrieved_at_utc=row.result_available_at_utc,
                raw_evidence_ref=f"archive://{evidence_id}",
                raw_sha256="a" * 64,
                parser_version="test-parser-1",
                licence_basis="synthetic test evidence",
                licence_status="approved", licence_reference="licence-review:synthetic",
                licence_reviewed_by="licence-reviewer",
                licence_reviewed_at_utc=row.result_available_at_utc + timedelta(minutes=2),
                adjudication_status="accepted",
                adjudicated_by="test-reviewer",
                adjudicated_at_utc=row.result_available_at_utc + timedelta(minutes=1),
            ))
    return records


def test_rolling_origin_benchmark_scores_only_future_fixtures():
    history = synthetic_history()
    result = benchmark_expected_goals_models(
        history,
        competition="League",
        fold_cutoffs_utc=[
            START + timedelta(days=24),
            START + timedelta(days=36),
        ],
        decayed_half_life_days=180.0,
        decayed_prior_strength=8.0,
        availability_evidence=synthetic_evidence(history),
    )
    assert result["fold_count"] == 2
    assert [fold["training_rows"] for fold in result["folds"]] == [24, 36]
    assert [fold["test_rows"] for fold in result["folds"]] == [11, 11]
    assert result["input_quality"] == {
        "input_rows": 48,
        "competition_rows": 48,
        "non_competition_rows_ignored": 0,
        "duplicate_competition_match_ids": 0,
    }
    assert [fold["data_quality"]["test_scoring_coverage"] for fold in result["folds"]] == [1.0, 1.0]
    assert [fold["data_quality"]["training_rows_excluded_result_unavailable_at_cutoff"] for fold in result["folds"]] == [0, 0]
    assert set(result["overall"]) == {
        "model_11_attack_defence",
        "venue_split_shrinkage",
        "time_decayed_venue_split",
        "competition_average",
    }
    for metrics in result["overall"].values():
        assert metrics["sample_size"] == 22
        assert metrics["home_goals"]["mae"] >= 0
        assert metrics["away_goals"]["rmse"] >= 0
        assert 0 <= metrics["over_2_5"]["brier_score"] <= 1
        assert metrics["over_2_5"]["log_loss"] >= 0
    assert result["protocol"]["promotion_authorized"] is False
    assert set(result["paired_comparisons"]) == {
        "venue_split_shrinkage", "time_decayed_venue_split", "competition_average"
    }
    for comparison in result["paired_comparisons"].values():
        assert comparison["goals_mae"]["paired_fixture_count"] == 22
        assert len(comparison["goals_mae"]["bootstrap_95_percent_interval"]) == 2
        assert comparison["over_2_5_brier"]["interpretation"].startswith("negative favours")


def test_benchmark_rejects_missing_or_non_chronological_folds():
    history = synthetic_history()
    try:
        benchmark_expected_goals_models(
            history, competition="League", fold_cutoffs_utc=[],
            decayed_half_life_days=180.0, decayed_prior_strength=8.0,
            availability_evidence=synthetic_evidence(history),
        )
    except ValueError as error:
        assert "non-empty" in str(error)
    else:
        raise AssertionError("empty folds should be rejected")
    try:
        benchmark_expected_goals_models(
            history, competition="League",
            fold_cutoffs_utc=[START + timedelta(days=30), START + timedelta(days=20)],
            decayed_half_life_days=180.0, decayed_prior_strength=8.0,
            availability_evidence=synthetic_evidence(history),
        )
    except ValueError as error:
        assert "ascending" in str(error)
    else:
        raise AssertionError("unordered folds should be rejected")



def test_benchmark_rejects_naive_match_timestamps_and_invalid_decay_parameters():
    history = synthetic_history()
    naive = history[0]
    history[0] = MatchRecord(
        naive.match_id, naive.kickoff_utc.replace(tzinfo=None), naive.competition,
        naive.home_team, naive.away_team, naive.home_goals, naive.away_goals,
        naive.source, naive.retrieved_at_utc, naive.result_available_at_utc,
        naive.result_availability_evidence_ids,
    )
    with pytest.raises(ValueError, match="timezone-aware"):
        benchmark_expected_goals_models(
            history, competition="League",
            fold_cutoffs_utc=[START + timedelta(days=24)],
            decayed_half_life_days=180.0, decayed_prior_strength=8.0,
            availability_evidence=synthetic_evidence(history),
        )
    with pytest.raises(ValueError, match="decayed_half_life_days"):
        benchmark_expected_goals_models(
            synthetic_history(), competition="League",
            fold_cutoffs_utc=[START + timedelta(days=24)],
            decayed_half_life_days=0.0, decayed_prior_strength=8.0,
            availability_evidence=synthetic_evidence(history),
        )



def test_benchmark_reports_late_result_exclusions_and_rejects_duplicate_match_ids():
    history = synthetic_history()
    row = history[2]
    history[2] = MatchRecord(
        row.match_id, row.kickoff_utc, row.competition, row.home_team, row.away_team,
        row.home_goals, row.away_goals, row.source, START + timedelta(days=30), START + timedelta(days=30),
        row.result_availability_evidence_ids,
    )
    result = benchmark_expected_goals_models(
        history, competition="League",
        fold_cutoffs_utc=[START + timedelta(days=24)],
        decayed_half_life_days=180.0, decayed_prior_strength=8.0,
            availability_evidence=synthetic_evidence(history),
    )
    quality = result["folds"][0]["data_quality"]
    assert quality["training_rows_excluded_result_unavailable_at_cutoff"] == 1
    assert quality["training_candidates_before_result_availability_filter"] == 24
    assert quality["test_scoring_coverage"] == 1.0

    duplicate = history + [history[0]]
    with pytest.raises(ValueError, match="duplicate match_id"):
        benchmark_expected_goals_models(
            duplicate, competition="League",
            fold_cutoffs_utc=[START + timedelta(days=24)],
            decayed_half_life_days=180.0, decayed_prior_strength=8.0,
            availability_evidence=synthetic_evidence(history),
        )



def test_benchmark_uses_availability_not_dataset_retrieval_time():
    history = synthetic_history()
    history = [
        MatchRecord(
            row.match_id, row.kickoff_utc, row.competition, row.home_team,
            row.away_team, row.home_goals, row.away_goals, row.source,
            START + timedelta(days=90), row.result_available_at_utc,
            row.result_availability_evidence_ids,
        )
        for row in history
    ]
    result = benchmark_expected_goals_models(
        history, competition="League",
        fold_cutoffs_utc=[START + timedelta(days=24)],
        decayed_half_life_days=180.0, decayed_prior_strength=8.0,
            availability_evidence=synthetic_evidence(history),
    )
    assert result["folds"][0]["training_rows"] == 24
    assert result["folds"][0]["data_quality"]["training_rows_missing_result_availability_evidence"] == 0


def test_benchmark_counts_missing_availability_and_excludes_unknown_rows():
    history = synthetic_history()
    history = [
        MatchRecord(
            row.match_id, row.kickoff_utc, row.competition, row.home_team,
            row.away_team, row.home_goals, row.away_goals, row.source,
            row.retrieved_at_utc, None if index < 4 else row.result_available_at_utc,
            () if index < 4 else row.result_availability_evidence_ids,
        )
        for index, row in enumerate(history)
    ]
    result = benchmark_expected_goals_models(
        history, competition="League",
        fold_cutoffs_utc=[START + timedelta(days=24)],
        decayed_half_life_days=180.0, decayed_prior_strength=8.0,
            availability_evidence=synthetic_evidence(history),
    )
    quality = result["folds"][0]["data_quality"]
    assert quality["training_rows_missing_result_availability_evidence"] == 4
    assert result["folds"][0]["training_rows"] == 20


def test_benchmark_rejects_unsubstantiated_result_availability_timestamp():
    history = synthetic_history()
    row = history[0]
    history[0] = MatchRecord(
        row.match_id, row.kickoff_utc, row.competition, row.home_team,
        row.away_team, row.home_goals, row.away_goals, row.source,
        row.retrieved_at_utc, row.result_available_at_utc, (),
    )
    with pytest.raises(ValueError, match="require adjudicated evidence identifiers"):
        benchmark_expected_goals_models(
            history, competition="League",
            fold_cutoffs_utc=[START + timedelta(days=24)],
            decayed_half_life_days=180.0, decayed_prior_strength=8.0,
            availability_evidence=synthetic_evidence(history),
        )



def test_benchmark_rejects_unknown_pending_mismatched_and_timestamp_mismatched_evidence():
    history = synthetic_history()
    cutoff = [START + timedelta(days=24)]

    unknown = synthetic_history()
    row = unknown[0]
    unknown[0] = MatchRecord(
        row.match_id, row.kickoff_utc, row.competition, row.home_team, row.away_team,
        row.home_goals, row.away_goals, row.source, row.retrieved_at_utc,
        row.result_available_at_utc, ("missing-evidence",),
    )
    with pytest.raises(ValueError, match="missing availability evidence"):
        benchmark_expected_goals_models(
            unknown, competition="League", fold_cutoffs_utc=cutoff,
            decayed_half_life_days=180.0, decayed_prior_strength=8.0,
            availability_evidence=synthetic_evidence(history),
        )

    pending = synthetic_evidence(history)
    pending[0] = ResultAvailabilityEvidence(
        evidence_id=pending[0].evidence_id, match_id=pending[0].match_id,
        source_name=pending[0].source_name, canonical_url=pending[0].canonical_url,
        observed_at_utc=pending[0].observed_at_utc, timestamp_kind="exact_publication",
        retrieved_at_utc=pending[0].retrieved_at_utc, raw_evidence_ref=pending[0].raw_evidence_ref,
        raw_sha256=pending[0].raw_sha256, parser_version=pending[0].parser_version,
        licence_basis=pending[0].licence_basis,
    )
    with pytest.raises(ValueError, match="not accepted exact-publication"):
        benchmark_expected_goals_models(
            history, competition="League", fold_cutoffs_utc=cutoff,
            decayed_half_life_days=180.0, decayed_prior_strength=8.0,
            availability_evidence=pending,
        )

    mismatched = synthetic_evidence(history)
    first = mismatched[0]
    mismatched[0] = ResultAvailabilityEvidence(
        evidence_id=first.evidence_id, match_id="different-match",
        source_name=first.source_name, canonical_url=first.canonical_url,
        observed_at_utc=first.observed_at_utc, timestamp_kind="exact_publication",
        retrieved_at_utc=first.retrieved_at_utc, raw_evidence_ref=first.raw_evidence_ref,
        raw_sha256=first.raw_sha256, parser_version=first.parser_version,
        licence_basis=first.licence_basis, licence_status="approved",
        licence_reference="licence-review:mismatch", licence_reviewed_by="licence-reviewer",
        licence_reviewed_at_utc=first.retrieved_at_utc + timedelta(minutes=2),
        adjudication_status="accepted",
        adjudicated_by="reviewer", adjudicated_at_utc=first.observed_at_utc + timedelta(minutes=1),
    )
    with pytest.raises(ValueError, match="different match"):
        benchmark_expected_goals_models(
            history, competition="League", fold_cutoffs_utc=cutoff,
            decayed_half_life_days=180.0, decayed_prior_strength=8.0,
            availability_evidence=mismatched,
        )

    timestamp_mismatch = synthetic_evidence(history)
    first = timestamp_mismatch[0]
    timestamp_mismatch[0] = ResultAvailabilityEvidence(
        evidence_id=first.evidence_id, match_id=first.match_id,
        source_name=first.source_name, canonical_url=first.canonical_url,
        observed_at_utc=first.observed_at_utc + timedelta(minutes=2),
        timestamp_kind="exact_publication", retrieved_at_utc=first.retrieved_at_utc + timedelta(minutes=2),
        raw_evidence_ref=first.raw_evidence_ref, raw_sha256=first.raw_sha256,
        parser_version=first.parser_version, licence_basis=first.licence_basis,
        licence_status="approved", licence_reference="licence-review:timestamp",
        licence_reviewed_by="licence-reviewer",
        licence_reviewed_at_utc=first.retrieved_at_utc + timedelta(minutes=3),
        adjudication_status="accepted", adjudicated_by="reviewer",
        adjudicated_at_utc=first.observed_at_utc + timedelta(minutes=3),
    )
    with pytest.raises(ValueError, match="timestamp does not match"):
        benchmark_expected_goals_models(
            history, competition="League", fold_cutoffs_utc=cutoff,
            decayed_half_life_days=180.0, decayed_prior_strength=8.0,
            availability_evidence=timestamp_mismatch,
        )


def test_benchmark_excludes_result_available_exactly_at_fold_cutoff():
    history = synthetic_history()
    cutoff = START + timedelta(days=24)
    row = history[23]
    exact_cutoff_evidence = ResultAvailabilityEvidence(
        evidence_id="evidence-23",
        match_id=row.match_id,
        source_name="Synthetic adjudicated benchmark fixture",
        canonical_url=f"https://example.org/matches/{row.match_id}",
        observed_at_utc=cutoff,
        timestamp_kind="exact_publication",
        retrieved_at_utc=cutoff + timedelta(minutes=5),
        raw_evidence_ref="archive://evidence-23",
        raw_sha256="a" * 64,
        parser_version="test-parser-1",
        licence_basis="synthetic test evidence",
        licence_status="approved", licence_reference="licence-review:cutoff",
        licence_reviewed_by="licence-reviewer",
        licence_reviewed_at_utc=cutoff + timedelta(minutes=7),
        adjudication_status="accepted",
        adjudicated_by="test-reviewer",
        adjudicated_at_utc=cutoff + timedelta(minutes=6),
    )
    history[23] = MatchRecord(
        row.match_id, row.kickoff_utc, row.competition, row.home_team,
        row.away_team, row.home_goals, row.away_goals, row.source,
        row.retrieved_at_utc, cutoff, row.result_availability_evidence_ids,
    )
    evidence = synthetic_evidence(history)
    evidence = [item for item in evidence if item.match_id != row.match_id]
    evidence.append(exact_cutoff_evidence)

    result = benchmark_expected_goals_models(
        history, competition="League",
        fold_cutoffs_utc=[cutoff],
        decayed_half_life_days=180.0, decayed_prior_strength=8.0,
        availability_evidence=evidence,
    )
    fold = result["folds"][0]
    assert fold["training_rows"] == 23
    assert fold["data_quality"]["training_rows_excluded_result_unavailable_at_cutoff"] == 1

def test_benchmark_reports_availability_eligibility_by_competition_year_and_source():
    history = synthetic_history()
    row = history[0]
    history[0] = MatchRecord(
        row.match_id, row.kickoff_utc, row.competition, row.home_team, row.away_team,
        row.home_goals, row.away_goals, row.source, row.retrieved_at_utc, None, (),
    )
    report = benchmark_expected_goals_models(
        history, competition="League",
        fold_cutoffs_utc=[START + timedelta(days=24)],
        decayed_half_life_days=180.0, decayed_prior_strength=8.0,
        availability_evidence=synthetic_evidence(history),
    )["availability_eligibility"]
    assert report["grouping"] == ["competition", "kickoff_year", "source"]
    assert report["totals"]["rows"] == 48
    assert report["totals"]["accepted_exact_publication"] == 47
    assert report["totals"]["unknown"] == 1
    assert report["totals"]["strict_eligible"] == 47
    assert report["totals"]["excluded"] == 1
    assert report["groups"] == [{
        "competition": "League", "kickoff_year": 2026,
        "source": "synthetic-benchmark-test",
        "rows": 48, "accepted_exact_publication": 47,
        "upper_bound_only": 0, "proxy_derived": 0, "unknown": 1,
        "conflicts": 0, "strict_eligible": 47, "excluded": 1,
    }]


def test_availability_report_distinguishes_upper_bounds_and_conflicts():
    history = synthetic_history()
    evidence = synthetic_evidence(history)

    for index in (0, 1):
        row = history[index]
        history[index] = MatchRecord(
            row.match_id, row.kickoff_utc, row.competition, row.home_team,
            row.away_team, row.home_goals, row.away_goals, row.source,
            row.retrieved_at_utc, None, (),
        )

    upper = evidence[0]
    evidence[0] = ResultAvailabilityEvidence(
        evidence_id=upper.evidence_id, match_id=upper.match_id,
        source_name=upper.source_name, canonical_url=upper.canonical_url,
        observed_at_utc=upper.observed_at_utc,
        timestamp_kind="first_seen_upper_bound",
        retrieved_at_utc=upper.retrieved_at_utc,
        raw_evidence_ref=upper.raw_evidence_ref, raw_sha256=upper.raw_sha256,
        parser_version=upper.parser_version, licence_basis=upper.licence_basis,
    )
    conflict = evidence[1]
    evidence[1] = ResultAvailabilityEvidence(
        evidence_id=conflict.evidence_id, match_id=conflict.match_id,
        source_name=conflict.source_name, canonical_url=conflict.canonical_url,
        observed_at_utc=conflict.observed_at_utc,
        timestamp_kind="exact_publication",
        retrieved_at_utc=conflict.retrieved_at_utc,
        raw_evidence_ref=conflict.raw_evidence_ref, raw_sha256=conflict.raw_sha256,
        parser_version=conflict.parser_version, licence_basis=conflict.licence_basis,
        adjudication_status="conflict",
    )

    report = benchmark_expected_goals_models(
        history, competition="League",
        fold_cutoffs_utc=[START + timedelta(days=24)],
        decayed_half_life_days=180.0, decayed_prior_strength=8.0,
        availability_evidence=evidence,
    )["availability_eligibility"]
    assert report["totals"]["upper_bound_only"] == 1
    assert report["totals"]["conflicts"] == 1
    assert report["totals"]["strict_eligible"] == 46
    assert report["totals"]["excluded"] == 2


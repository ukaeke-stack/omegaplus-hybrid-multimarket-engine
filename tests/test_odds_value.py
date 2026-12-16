from datetime import datetime, timedelta, timezone
from dataclasses import replace
import sqlite3

import pytest

from omegaplus_engine.markets.contracts import Prediction
from omegaplus_engine.odds.ledger import OddsQuoteLedger
from omegaplus_engine.odds.quotes import OddsQuote
from omegaplus_engine.odds.source_reviews import SourceLicenceReview
from omegaplus_engine.odds.model_approvals import ModelValueApproval
from omegaplus_engine.odds.value import analyze_binary_market_value

UTC = timezone.utc
KICKOFF = datetime(2026, 12, 20, 14, 0, tzinfo=UTC)
AS_OF = datetime(2026, 12, 20, 11, 2, tzinfo=UTC)
GENERATED = datetime(2026, 12, 20, 11, 0, tzinfo=UTC)
TERMS = "https://feed.example/terms-v1"


def setup_case(*, approved_source=True):
    ledger = OddsQuoteLedger()
    if approved_source:
        ledger.append_source_review(SourceLicenceReview(
            review_id="source-review-1", source_id="feed-1", decision="approved",
            terms_reference=TERMS, evidence_reference="audit:source-approval",
            reviewer_id="reviewer-1", reviewed_at_utc=GENERATED - timedelta(hours=2),
            effective_from_utc=GENERATED - timedelta(hours=2),
        ))
    for selection, odds, seconds in (("over", 1.8, 0), ("under", 2.1, 10)):
        ledger.append(OddsQuote(
            quote_id=f"quote-{selection}", match_id="match-1", source_id="feed-1",
            bookmaker_id="book-1", market_id="over_2_5", selection=selection,
            decimal_odds=odds, quoted_at_utc=AS_OF - timedelta(seconds=30),
            retrieved_at_utc=AS_OF - timedelta(seconds=seconds), kickoff_utc=KICKOFF,
            source_record_id=f"event-{selection}", raw_payload_sha256=("a" if selection == "over" else "b") * 64,
            source_terms_reference=TERMS, licence_status="approved",
        ))
    prediction = Prediction(
        match_id="match-1", market_id="over_2_5",
        probabilities={"over": 0.56, "under": 0.44},
        generated_at_utc=GENERATED, model_id="goal-model", model_version="v3",
        fit_cutoff_utc=GENERATED - timedelta(days=30),
        dataset_fingerprint="dataset-sha256-2026-12", feature_version="features-v2",
    )
    approval = ModelValueApproval(
        approval_id="model-approval-1", model_id="goal-model", model_version="v3",
        market_id="over_2_5", dataset_fingerprint="dataset-sha256-2026-12",
        feature_version="features-v2", evidence_reference="audit:holdout-and-shadow-review",
        approver_id="independent-reviewer", approved_at_utc=GENERATED - timedelta(days=1),
        effective_from_utc=GENERATED - timedelta(days=1),
    )
    ledger.append_model_value_approval(approval)
    return ledger, prediction, approval


def analyze(ledger, prediction, approval, **kwargs):
    options = dict(
        as_of_utc=AS_OF, max_quote_age=timedelta(minutes=5),
        max_snapshot_skew=timedelta(seconds=30),
        probability_intervals={"over": (0.52, 0.60), "under": (0.40, 0.48)},
    )
    options.update(kwargs)
    return analyze_binary_market_value(
        ledger, ["quote-over", "quote-under"], prediction, approval.approval_id, **options
    )


def test_binary_market_margin_removal_and_ev_bounds():
    ledger, prediction, approval = setup_case()
    result = analyze(ledger, prediction, approval)
    assert result["overround"] == pytest.approx((1 / 1.8) + (1 / 2.1))
    assert sum(x["de_vigged_market_probability"] for x in result["outcomes"].values()) == pytest.approx(1)
    over = result["outcomes"]["over"]
    assert over["expected_return_per_unit"] == pytest.approx(0.56 * 1.8 - 1)
    assert over["expected_return_interval"] == pytest.approx([0.52 * 1.8 - 1, 0.60 * 1.8 - 1])
    assert result["execution_authorized"] is False
    assert result["bet_recommendation"] is False
    assert result["analysis_fingerprint"].startswith("sha256:")


def test_unapproved_source_quotes_fail_closed():
    ledger, prediction, approval = setup_case(approved_source=False)
    with pytest.raises(ValueError, match="lack authoritative source approval"):
        analyze(ledger, prediction, approval)


def test_model_approval_must_match_prediction():
    ledger, prediction, approval = setup_case()
    wrong = ModelValueApproval(
        approval_id="wrong", model_id="different-model", model_version="v3",
        market_id="over_2_5", dataset_fingerprint="dataset-sha256-2026-12",
        feature_version="features-v2", evidence_reference="audit:wrong",
        approver_id="reviewer", approved_at_utc=GENERATED - timedelta(days=1),
        effective_from_utc=GENERATED - timedelta(days=1),
    )
    ledger.append_model_value_approval(wrong)
    with pytest.raises(ValueError, match="does not match"):
        analyze(ledger, prediction, wrong)


def test_prediction_fixture_mismatch_is_rejected():
    ledger, prediction, approval = setup_case()
    mismatched = Prediction(
        match_id="different-match", market_id=prediction.market_id,
        probabilities=dict(prediction.probabilities), generated_at_utc=prediction.generated_at_utc,
        model_id=prediction.model_id, model_version=prediction.model_version,
        fit_cutoff_utc=prediction.fit_cutoff_utc,
        dataset_fingerprint=prediction.dataset_fingerprint, feature_version=prediction.feature_version,
    )
    with pytest.raises(ValueError, match="identity does not match"):
        analyze(ledger, mismatched, approval)


def test_prediction_staleness_is_rejected():
    ledger, prediction, approval = setup_case()
    with pytest.raises(ValueError, match="stale"):
        analyze(ledger, prediction, approval, max_prediction_age=timedelta(minutes=1))


def test_missing_probability_interval_is_rejected():
    ledger, prediction, approval = setup_case()
    with pytest.raises(ValueError, match="cover every"):
        analyze(ledger, prediction, approval, probability_intervals={"over": (0.5, 0.6)})


def test_probability_interval_must_contain_point_estimate():
    ledger, prediction, approval = setup_case()
    with pytest.raises(ValueError, match="must contain"):
        analyze(ledger, prediction, approval,
                probability_intervals={"over": (0.57, 0.60), "under": (0.40, 0.48)})


def test_incomplete_market_snapshot_is_rejected():
    ledger, prediction, approval = setup_case()
    with pytest.raises(ValueError, match="exactly one unique quote"):
        analyze_binary_market_value(
            ledger, ["quote-over"], prediction, approval.approval_id,
            {"over": (0.52, 0.60), "under": (0.40, 0.48)},
            as_of_utc=AS_OF, max_quote_age=timedelta(minutes=5),
        )


def test_stale_quote_snapshot_is_rejected():
    ledger, prediction, approval = setup_case()
    with pytest.raises(ValueError, match="stale"):
        analyze(ledger, prediction, approval, max_quote_age=timedelta(seconds=1))


def test_source_licence_expiry_at_analysis_time_fails_closed():
    ledger, prediction, approval = setup_case()
    expiring = SourceLicenceReview(
        review_id="source-review-expiring", source_id="feed-1", decision="approved",
        terms_reference=TERMS, evidence_reference="audit:temporary-approval",
        reviewer_id="reviewer-1", reviewed_at_utc=AS_OF - timedelta(minutes=1),
        effective_from_utc=AS_OF - timedelta(minutes=1),
        expires_at_utc=AS_OF + timedelta(minutes=1),
    )
    ledger.append_source_review(expiring)
    with pytest.raises(ValueError, match="lack authoritative source approval"):
        analyze(ledger, prediction, approval, as_of_utc=AS_OF + timedelta(minutes=2))


def test_model_approval_expiry_at_analysis_time_fails_closed():
    ledger, prediction, approval = setup_case()
    expiring = replace(approval, approval_id="model-expiring", expires_at_utc=AS_OF + timedelta(minutes=1))
    ledger.append_model_value_approval(expiring)
    with pytest.raises(ValueError, match="expired"):
        analyze(ledger, prediction, expiring, as_of_utc=AS_OF + timedelta(minutes=2))


def test_model_approval_append_is_idempotent_and_collision_safe():
    ledger, _, approval = setup_case()
    assert ledger.append_model_value_approval(approval) == approval.approval_id
    altered = replace(approval, evidence_reference="audit:changed-evidence")
    with pytest.raises(ValueError, match="collision"):
        ledger.append_model_value_approval(altered)


def test_model_approval_records_are_append_only(tmp_path):
    ledger, _, approval = setup_case()
    database = tmp_path / "approvals.sqlite"
    persistent = OddsQuoteLedger(database)
    persistent.append_model_value_approval(approval)
    with sqlite3.connect(database) as connection:
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            connection.execute("DELETE FROM model_value_approvals")



def test_probability_intervals_must_be_complementary():
    ledger, prediction, approval = setup_case()
    with pytest.raises(ValueError, match="complementary"):
        analyze(ledger, prediction, approval,
                probability_intervals={"over": (0.52, 0.60), "under": (0.39, 0.48)})


def test_value_diagnostic_requires_positive_lower_bound_for_robust_label():
    ledger, prediction, approval = setup_case()
    result = analyze(ledger, prediction, approval)
    assert result["outcomes"]["over"]["diagnostic_classification"] == "positive_at_point_estimate_only"
    assert result["outcomes"]["over"]["break_even_probability"] == pytest.approx(1 / 1.8)


def test_probability_intervals_must_be_jointly_feasible():
    ledger, prediction, approval = setup_case()
    with pytest.raises(ValueError, match="jointly infeasible"):
        analyze(
            ledger, prediction, approval,
            probability_intervals={"over": (0.60, 0.80), "under": (0.50, 0.70)},
        )


def test_value_report_names_de_vig_method_and_edge_interval():
    ledger, prediction, approval = setup_case()
    result = analyze(ledger, prediction, approval)
    assert result["de_vig_method"] == "proportional_normalization"
    assert result["outcomes"]["over"]["probability_edge_interval"][0] <= result["outcomes"]["over"]["probability_edge"]
    assert result["outcomes"]["over"]["probability_edge_interval"][1] >= result["outcomes"]["over"]["probability_edge"]

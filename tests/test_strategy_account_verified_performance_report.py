import pytest

from omegaplus_engine.strategy.account_verified_performance_report import (
    AccountVerifiedPerformanceReportService,
)


class ReportBuilder:
    def __init__(self, report):
        self.report = report
        self.calls = []

    def build(self, account_id, market_id, candidate_id, **kwargs):
        self.calls.append((account_id, market_id, candidate_id, kwargs))
        return self.report


class Verifier:
    def __init__(self, result):
        self.result = result
        self.calls = []

    def verify_account_settlements(self, **kwargs):
        self.calls.append(kwargs)
        return self.result


def _report(account="acct-a"):
    return {
        "account_id": account,
        "market_id": "over_2_5",
        "candidate_id": "champion",
        "settled_count": 1,
        "settlement_evidence": [{
            "settlement_id": "s-1",
            "forecast_id": "f-1",
            "outcome": 1,
            "home_goals": 2,
            "away_goals": 1,
        }],
    }


def _proof(account="acct-a"):
    return {
        "status": "verified_audit_backed",
        "audit_fingerprint": "sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
        "verified_settlements": [{
            "account_id": account,
            "market_id": "over_2_5",
            "candidate_id": "champion",
            "settlement_id": "s-1",
            "forecast_id": "f-1",
            "verification": "verified",
            "home_goals": 2,
            "away_goals": 1,
            "outcome": 1,
            "audit_event_fingerprint": "sha256:bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
            "verified_source_ids": ["provider-a", "provider-b"],
            "independence_group_ids": ["group-a", "group-b"],
            "policy_version": "trust-policy-v1",
            "consensus_fingerprint": "sha256:consensus",
        }],
    }


def test_account_report_is_only_published_after_exact_scoped_audit_verification():
    builder = ReportBuilder(_report())
    verifier = Verifier(_proof())
    service = AccountVerifiedPerformanceReportService(builder, verifier)

    result = service.build_for_account("acct-a", "over_2_5", "champion", page_size=25)

    assert builder.calls == [("acct-a", "over_2_5", "champion", {"page_size": 25})]
    assert verifier.calls[0]["account_id"] == "acct-a"
    assert verifier.calls[0]["market_id"] == "over_2_5"
    assert result["settlement_verification"] == "verified_audit_backed"
    assert result["settlement_evidence"][0]["verification"] == "verified_audit_match"
    assert result["settlement_evidence"][0]["independence_group_ids"] == ["group-a", "group-b"]
    assert result["verification_audit_fingerprint"] == "sha256:batch"
    assert result["report_id"] == result["report_fingerprint"]


def test_unverified_status_is_fail_closed():
    service = AccountVerifiedPerformanceReportService(
        ReportBuilder(_report()), Verifier({"status": "unverified", "verified_settlements": []})
    )
    with pytest.raises(PermissionError, match="not backed"):
        service.build_for_account("acct-a", "over_2_5", "champion")


def test_partial_or_extra_verifier_rows_are_rejected():
    proof = _proof()
    proof["verified_settlements"].append({
        **proof["verified_settlements"][0],
        "settlement_id": "other-settlement",
        "forecast_id": "other-forecast",
    })
    service = AccountVerifiedPerformanceReportService(ReportBuilder(_report()), Verifier(proof))
    with pytest.raises(PermissionError, match="exactly cover"):
        service.build_for_account("acct-a", "over_2_5", "champion")


def test_cross_account_proof_is_rejected():
    service = AccountVerifiedPerformanceReportService(
        ReportBuilder(_report()),
        Verifier(_proof(account="acct-b")),
    )
    with pytest.raises(PermissionError, match="scope"):
        service.build_for_account("acct-a", "over_2_5", "champion")


def test_account_report_identity_mismatch_is_rejected_before_verifier():
    verifier = Verifier(_proof())
    service = AccountVerifiedPerformanceReportService(
        ReportBuilder(_report(account="acct-b")), verifier
    )
    with pytest.raises(PermissionError, match="identity"):
        service.build_for_account("acct-a", "over_2_5", "champion")
    assert verifier.calls == []


def test_independence_groups_must_be_distinct():
    proof = _proof()
    proof["verified_settlements"][0]["independence_group_ids"] = ["same", "same"]
    service = AccountVerifiedPerformanceReportService(ReportBuilder(_report()), Verifier(proof))
    with pytest.raises(PermissionError, match="independent source"):
        service.build_for_account("acct-a", "over_2_5", "champion")


def test_verified_score_mismatch_is_rejected():
    proof = _proof()
    proof["verified_settlements"][0]["home_goals"] = 0
    service = AccountVerifiedPerformanceReportService(ReportBuilder(_report()), Verifier(proof))
    with pytest.raises(PermissionError, match="score or outcome"):
        service.build_for_account("acct-a", "over_2_5", "champion")


def test_missing_batch_audit_fingerprint_is_rejected():
    proof = _proof()
    proof.pop("audit_fingerprint")
    service = AccountVerifiedPerformanceReportService(ReportBuilder(_report()), Verifier(proof))
    with pytest.raises(PermissionError, match="batch audit fingerprint"):
        service.build_for_account("acct-a", "over_2_5", "champion")

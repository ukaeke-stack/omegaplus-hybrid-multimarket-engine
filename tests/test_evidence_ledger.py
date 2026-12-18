from datetime import datetime, timezone

import pytest

from omegaplus_engine.data.evidence_ledger import (
    AdjudicationDecision,
    EvidenceLedger,
    EvidenceRecord,
)


NOW = "2026-12-18T12:00:00Z"


def evidence(eid, publisher, authority="reputable_media", score=(2, 1)):
    return EvidenceRecord(
        evidence_id=eid,
        discrepancy_id="disc-1",
        source_id=publisher.lower().replace(" ", "_"),
        publisher=publisher,
        authority_class=authority,
        url=f"https://{publisher.lower().replace(' ', '')}.example/match",
        observed_at_utc=NOW,
        claim=f"Reported final score {score[0]}-{score[1]}",
        home_goals=score[0],
        away_goals=score[1],
    )


def decision(**overrides):
    values = dict(
        decision_id="decision-1",
        discrepancy_id="disc-1",
        status="confirmed_score",
        reviewer_id="reviewer-17",
        rationale="Primary official result corroborated by an independent publisher.",
        evidence_ids=("ev-1", "ev-2"),
        decided_at_utc=NOW,
        confirmed_home_goals=2,
        confirmed_away_goals=1,
    )
    values.update(overrides)
    return AdjudicationDecision(**values)


def test_evidence_and_human_decision_are_appended_and_hash_chained(tmp_path):
    ledger = EvidenceLedger(tmp_path / "audit.jsonl")
    ledger.add_evidence(evidence("ev-1", "League", "primary_official"))
    ledger.add_evidence(evidence("ev-2", "Independent News"))
    ledger.record_decision(decision())
    events = ledger.read_events()
    assert [event["event_type"] for event in events] == [
        "evidence_added", "evidence_added", "decision_recorded"
    ]
    assert len({event["event_hash"] for event in events}) == 3
    assert ledger.decisions_for("disc-1")


def test_confirmed_score_requires_primary_official_source(tmp_path):
    ledger = EvidenceLedger(tmp_path / "audit.jsonl")
    ledger.add_evidence(evidence("ev-1", "Outlet A"))
    ledger.add_evidence(evidence("ev-2", "Outlet B"))
    with pytest.raises(ValueError, match="primary official"):
        ledger.record_decision(decision())


def test_confirmed_score_requires_two_publishers(tmp_path):
    ledger = EvidenceLedger(tmp_path / "audit.jsonl")
    ledger.add_evidence(evidence("ev-1", "League", "primary_official"))
    ledger.add_evidence(evidence("ev-2", "League", "primary_official"))
    with pytest.raises(ValueError, match="two independent publishers"):
        ledger.record_decision(decision())


def test_confirmed_score_must_match_cited_evidence(tmp_path):
    ledger = EvidenceLedger(tmp_path / "audit.jsonl")
    ledger.add_evidence(evidence("ev-1", "League", "primary_official"))
    ledger.add_evidence(evidence("ev-2", "Independent News", score=(0, 0)))
    with pytest.raises(ValueError, match="not supported"):
        ledger.record_decision(decision())


def test_decision_cannot_reference_other_discrepancy(tmp_path):
    ledger = EvidenceLedger(tmp_path / "audit.jsonl")
    ledger.add_evidence(evidence("ev-1", "League", "primary_official"))
    ledger.add_evidence(evidence("ev-2", "Independent News"))
    with pytest.raises(ValueError, match="another discrepancy"):
        ledger.record_decision(decision(discrepancy_id="disc-elsewhere"))


def test_unresolved_decision_can_be_recorded_without_fake_score(tmp_path):
    ledger = EvidenceLedger(tmp_path / "audit.jsonl")
    ledger.add_evidence(evidence("ev-1", "League", "primary_official"))
    unresolved = decision(
        status="unresolved",
        evidence_ids=("ev-1",),
        confirmed_home_goals=None,
        confirmed_away_goals=None,
        rationale="Conflicting public evidence remains inconclusive.",
    )
    ledger.record_decision(unresolved)
    assert ledger.decisions_for("disc-1")[0]["payload"]["status"] == "unresolved"


def test_rejects_non_https_evidence_and_naive_timestamps():
    with pytest.raises(ValueError, match="HTTPS"):
        evidence("x", "Outlet").__class__(
            evidence_id="x", discrepancy_id="d", source_id="s", publisher="P",
            authority_class="reputable_media", url="http://bad.example",
            observed_at_utc=NOW, claim="claim"
        )
    with pytest.raises(ValueError, match="timezone-aware"):
        evidence("x", "Outlet").__class__(
            evidence_id="x", discrepancy_id="d", source_id="s", publisher="P",
            authority_class="reputable_media", url="https://good.example",
            observed_at_utc="2026-12-18T12:00:00", claim="claim"
        )


def test_detects_tampering(tmp_path):
    path = tmp_path / "audit.jsonl"
    ledger = EvidenceLedger(path)
    ledger.add_evidence(evidence("ev-1", "League", "primary_official"))
    path.write_text(path.read_text().replace("Reported final score 2-1", "Reported final score 9-9"))
    with pytest.raises(ValueError, match="event hash mismatch"):
        ledger.read_events()


def test_evidence_ids_cannot_be_reused(tmp_path):
    ledger = EvidenceLedger(tmp_path / "audit.jsonl")
    ledger.add_evidence(evidence("ev-1", "League", "primary_official"))
    with pytest.raises(ValueError, match="already exists"):
        ledger.add_evidence(evidence("ev-1", "Another publisher"))

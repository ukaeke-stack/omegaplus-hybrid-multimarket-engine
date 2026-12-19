"""Settle shadow forecasts only from the hash-verified adjudication ledger.

Evidence collection and adjudication remain explicit operator actions. This
module never scrapes result sites or decides which publisher is authoritative.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from omegaplus_engine.data.evidence_ledger import EvidenceLedger
from omegaplus_engine.validation.shadow_ledger import Over25ShadowLedger
from omegaplus_engine.validation.shadow_operations import ShadowOperationsJournal


def settle_from_adjudicated_evidence(
    shadow_ledger: Over25ShadowLedger,
    evidence_ledger: EvidenceLedger,
    journal: ShadowOperationsJournal,
    *,
    forecast_id: str,
    discrepancy_id: str,
    settled_at_utc: datetime,
    run_id: str,
) -> str:
    """Append a settlement from the latest confirmed, corroborated score decision.

    A later unresolved/rejected decision supersedes an earlier confirmation.
    The EvidenceLedger verifies its complete hash chain before any settlement.
    """
    if not isinstance(run_id, str) or not run_id.strip():
        raise ValueError("run_id must be non-empty")
    if settled_at_utc.tzinfo is None or settled_at_utc.utcoffset() is None:
        raise ValueError("settled_at_utc must be timezone-aware")

    forecast = shadow_ledger.get_forecast(forecast_id)
    if forecast.get("fixture_id") != discrepancy_id:
        raise ValueError("adjudication discrepancy_id does not match the forecast fixture_id")

    # read_events verifies every event hash and previous_hash link.
    events = evidence_ledger.read_events()
    decisions = [
        event for event in events
        if event.get("event_type") == "decision_recorded"
        and event.get("payload", {}).get("discrepancy_id") == discrepancy_id
    ]
    if not decisions:
        raise ValueError("no adjudication decision exists for this fixture discrepancy")
    decision_event = decisions[-1]
    decision = decision_event["payload"]
    if decision.get("status") != "confirmed_score":
        raise ValueError("latest adjudication is not a confirmed score; settlement remains pending")

    evidence_by_id = evidence_ledger.evidence_by_id()
    evidence_ids = decision.get("evidence_ids")
    if not isinstance(evidence_ids, list) or len(set(evidence_ids)) < 2:
        raise ValueError("confirmed decision lacks independent evidence references")
    try:
        selected = [evidence_by_id[item] for item in evidence_ids]
    except KeyError as exc:
        raise ValueError("adjudication references missing evidence") from exc
    if any(item.discrepancy_id != discrepancy_id for item in selected):
        raise ValueError("adjudication evidence belongs to a different discrepancy")
    publishers = {item.publisher.casefold() for item in selected}
    if len(publishers) < 2:
        raise ValueError("settlement requires two distinct evidence publishers")
    official = [item for item in selected if item.authority_class == "primary_official"]
    if not official:
        raise ValueError("settlement requires primary official score evidence")

    home_goals = decision.get("confirmed_home_goals")
    away_goals = decision.get("confirmed_away_goals")
    if (isinstance(home_goals, bool) or not isinstance(home_goals, int) or home_goals < 0
            or isinstance(away_goals, bool) or not isinstance(away_goals, int) or away_goals < 0):
        raise ValueError("adjudication does not contain a valid confirmed score")
    if not any(
        item.home_goals == home_goals and item.away_goals == away_goals
        for item in selected
    ):
        raise ValueError("confirmed score is not present in the cited evidence")

    official_record = sorted(official, key=lambda item: (item.observed_at_utc, item.evidence_id))[-1]
    result = int(home_goals + away_goals >= 3)
    settlement_id = shadow_ledger.settle(
        forecast_id,
        settled_at_utc=settled_at_utc,
        over25_result=result,
        result_source_url=official_record.url,
        publisher=official_record.publisher,
    )
    journal.record(
        occurred_at_utc=settled_at_utc,
        run_id=run_id,
        event_type="forecast_settled_from_adjudication",
        status="success",
        details={
            "forecast_id": forecast_id,
            "settlement_id": settlement_id,
            "discrepancy_id": discrepancy_id,
            "decision_id": decision.get("decision_id"),
            "decision_event_hash": decision_event.get("event_hash"),
            "reviewer_id": decision.get("reviewer_id"),
            "evidence_ids": evidence_ids,
            "confirmed_score": [home_goals, away_goals],
            "market": "over_2_5_goals",
            "result": result,
        },
    )
    return settlement_id

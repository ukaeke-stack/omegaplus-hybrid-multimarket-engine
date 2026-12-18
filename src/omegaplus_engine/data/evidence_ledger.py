"""Append-only evidence and human adjudication ledger for match discrepancies.

The ledger records claims and decisions; it never edits canonical source records.
A resolved score requires independent corroboration including a primary
competition/federation/club source. Decisions remain human-attributed.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit
from uuid import uuid4


GENESIS_HASH = "0" * 64
AUTHORITY_CLASSES = {
    "primary_official",
    "licensed_data_provider",
    "reputable_media",
    "other_public_source",
}
DECISION_STATUSES = {"confirmed_score", "unresolved", "rejected_claim"}


def _canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _parse_utc(value: str, field: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field} must be an ISO-8601 timestamp") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    return parsed.astimezone(timezone.utc)


@dataclass(frozen=True, slots=True)
class EvidenceRecord:
    evidence_id: str
    discrepancy_id: str
    source_id: str
    publisher: str
    authority_class: str
    url: str
    observed_at_utc: str
    claim: str
    home_goals: int | None = None
    away_goals: int | None = None

    def __post_init__(self) -> None:
        for name in ("evidence_id", "discrepancy_id", "source_id", "publisher", "claim"):
            if not getattr(self, name).strip():
                raise ValueError(f"{name} must be non-empty")
        if self.authority_class not in AUTHORITY_CLASSES:
            raise ValueError("unsupported authority_class")
        parsed = urlsplit(self.url)
        if parsed.scheme != "https" or not parsed.netloc or parsed.username or parsed.password:
            raise ValueError("evidence URL must be an absolute HTTPS URL without credentials")
        _parse_utc(self.observed_at_utc, "observed_at_utc")
        if (self.home_goals is None) != (self.away_goals is None):
            raise ValueError("both score values must be supplied together")
        if self.home_goals is not None and (self.home_goals < 0 or self.away_goals < 0):
            raise ValueError("evidence scores cannot be negative")


@dataclass(frozen=True, slots=True)
class AdjudicationDecision:
    decision_id: str
    discrepancy_id: str
    status: str
    reviewer_id: str
    rationale: str
    evidence_ids: tuple[str, ...]
    decided_at_utc: str
    confirmed_home_goals: int | None = None
    confirmed_away_goals: int | None = None

    def __post_init__(self) -> None:
        for name in ("decision_id", "discrepancy_id", "reviewer_id", "rationale"):
            if not getattr(self, name).strip():
                raise ValueError(f"{name} must be non-empty")
        if self.status not in DECISION_STATUSES:
            raise ValueError("unsupported adjudication status")
        _parse_utc(self.decided_at_utc, "decided_at_utc")
        if self.status == "confirmed_score":
            if self.confirmed_home_goals is None or self.confirmed_away_goals is None:
                raise ValueError("confirmed_score requires both score values")
            if self.confirmed_home_goals < 0 or self.confirmed_away_goals < 0:
                raise ValueError("confirmed score cannot be negative")
        elif self.confirmed_home_goals is not None or self.confirmed_away_goals is not None:
            raise ValueError("only confirmed_score decisions may contain a score")


class EvidenceLedger:
    """Hash-chained JSONL ledger. Use one writer process per ledger file."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.touch(exist_ok=True)

    def read_events(self) -> tuple[dict[str, Any], ...]:
        events: list[dict[str, Any]] = []
        previous_hash = GENESIS_HASH
        with self.path.open("r", encoding="utf-8") as handle:
            for line_number, line in enumerate(handle, start=1):
                if not line.strip():
                    raise ValueError(f"blank ledger line at {line_number}")
                try:
                    event = json.loads(line)
                except json.JSONDecodeError as exc:
                    raise ValueError(f"invalid ledger JSON at line {line_number}") from exc
                supplied_hash = event.pop("event_hash", None)
                if event.get("previous_hash") != previous_hash:
                    raise ValueError(f"broken hash chain at line {line_number}")
                expected_hash = hashlib.sha256(
                    (previous_hash + _canonical(event)).encode("utf-8")
                ).hexdigest()
                if supplied_hash != expected_hash:
                    raise ValueError(f"event hash mismatch at line {line_number}")
                event["event_hash"] = supplied_hash
                events.append(event)
                previous_hash = supplied_hash
        return tuple(events)

    def _append(self, event_type: str, payload: dict[str, Any]) -> dict[str, Any]:
        events = self.read_events()
        previous_hash = events[-1]["event_hash"] if events else GENESIS_HASH
        body = {
            "event_id": uuid4().hex,
            "event_type": event_type,
            "recorded_at_utc": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            "previous_hash": previous_hash,
            "payload": payload,
        }
        event_hash = hashlib.sha256(
            (previous_hash + _canonical(body)).encode("utf-8")
        ).hexdigest()
        event = {**body, "event_hash": event_hash}
        encoded = (_canonical(event) + "\n").encode("utf-8")
        descriptor = os.open(self.path, os.O_WRONLY | os.O_APPEND)
        try:
            with os.fdopen(descriptor, "ab", closefd=False) as handle:
                handle.write(encoded)
                handle.flush()
                os.fsync(handle.fileno())
        finally:
            os.close(descriptor)
        return event

    def add_evidence(self, evidence: EvidenceRecord) -> dict[str, Any]:
        existing = self.evidence_by_id()
        if evidence.evidence_id in existing:
            raise ValueError("evidence_id already exists")
        return self._append("evidence_added", asdict(evidence))

    def evidence_by_id(self) -> dict[str, EvidenceRecord]:
        result: dict[str, EvidenceRecord] = {}
        for event in self.read_events():
            if event["event_type"] == "evidence_added":
                evidence = EvidenceRecord(**event["payload"])
                if evidence.evidence_id in result:
                    raise ValueError("duplicate evidence_id in ledger")
                result[evidence.evidence_id] = evidence
        return result

    def record_decision(self, decision: AdjudicationDecision) -> dict[str, Any]:
        evidence = self.evidence_by_id()
        if not decision.evidence_ids:
            raise ValueError("decision must reference at least one evidence record")
        if len(set(decision.evidence_ids)) != len(decision.evidence_ids):
            raise ValueError("decision contains duplicate evidence IDs")
        missing = [item for item in decision.evidence_ids if item not in evidence]
        if missing:
            raise ValueError(f"decision references unknown evidence IDs: {missing}")
        selected = [evidence[item] for item in decision.evidence_ids]
        if any(item.discrepancy_id != decision.discrepancy_id for item in selected):
            raise ValueError("decision evidence belongs to another discrepancy")
        if decision.status == "confirmed_score":
            publishers = {item.publisher.casefold() for item in selected}
            if len(publishers) < 2:
                raise ValueError("confirmed score requires at least two independent publishers")
            if not any(item.authority_class == "primary_official" for item in selected):
                raise ValueError("confirmed score requires primary official evidence")
            score = (decision.confirmed_home_goals, decision.confirmed_away_goals)
            scored_evidence = [item for item in selected if item.home_goals is not None]
            if not scored_evidence or any(
                (item.home_goals, item.away_goals) != score for item in scored_evidence
            ):
                raise ValueError("confirmed score is not supported by all cited score evidence")
        return self._append("decision_recorded", asdict(decision))

    def decisions_for(self, discrepancy_id: str) -> tuple[dict[str, Any], ...]:
        return tuple(
            event for event in self.read_events()
            if event["event_type"] == "decision_recorded"
            and event["payload"]["discrepancy_id"] == discrepancy_id
        )

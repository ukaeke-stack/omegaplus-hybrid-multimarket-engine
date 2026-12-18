"""Append-only, hash-chained audit records for provider integrity decisions.

The ledger is an immutable in-memory value object and serialization contract.
Persistence, access control and durable storage remain responsibilities of the
calling repository/service layer. Appending never edits prior entries.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from enum import Enum
import hashlib
import json
from typing import Iterable


class AuditEventType(str, Enum):
    SOURCE_RETRIEVED = "source_retrieved"
    PROVIDER_INCIDENT = "provider_incident"
    FIXTURE_RECONCILED = "fixture_reconciled"
    CROSS_SOURCE_ANOMALY = "cross_source_anomaly"
    REVIEW_DISPOSITION = "review_disposition"
    RECOVERY_REVIEWED = "recovery_reviewed"
    SHADOW_SETTLEMENT_VERIFIED = "shadow_settlement_verified"


class ReviewDisposition(str, Enum):
    UNREVIEWED = "unreviewed"
    CONFIRMED = "confirmed"
    FALSE_POSITIVE = "false_positive"
    RESOLVED = "resolved"


@dataclass(frozen=True, slots=True)
class AuditEvent:
    """One immutable evidence event; references point to upstream evidence IDs."""

    event_id: str
    event_type: AuditEventType
    occurred_at_utc: datetime
    source_id: str | None = None
    retrieval_ids: tuple[str, ...] = ()
    incident_ids: tuple[str, ...] = ()
    fixture_ids: tuple[str, ...] = ()
    reconciliation_ref: str | None = None
    anomaly_fingerprint: str | None = None
    disposition: ReviewDisposition = ReviewDisposition.UNREVIEWED
    reviewer_ref: str | None = None
    evidence_refs: tuple[str, ...] = ()
    detail_code: str = ""

    def __post_init__(self) -> None:
        if not isinstance(self.event_id, str) or not self.event_id.strip():
            raise ValueError("event_id must be non-empty")
        if not isinstance(self.event_type, AuditEventType):
            raise TypeError("event_type must be AuditEventType")
        if not isinstance(self.occurred_at_utc, datetime) or (
            self.occurred_at_utc.tzinfo is None or self.occurred_at_utc.utcoffset() is None
        ):
            raise ValueError("occurred_at_utc must be timezone-aware")
        if self.source_id is not None and (not isinstance(self.source_id, str) or not self.source_id.strip()):
            raise ValueError("source_id must be non-empty when supplied")
        for field_name in ("retrieval_ids", "incident_ids", "fixture_ids", "evidence_refs"):
            values = getattr(self, field_name)
            if not isinstance(values, tuple):
                raise TypeError(f"{field_name} must be a tuple")
            if any(not isinstance(value, str) or not value.strip() for value in values):
                raise ValueError(f"{field_name} values must be non-empty strings")
            if len(values) != len(set(values)):
                raise ValueError(f"{field_name} cannot contain duplicates")
        for field_name in ("reconciliation_ref", "anomaly_fingerprint", "reviewer_ref"):
            value = getattr(self, field_name)
            if value is not None and (not isinstance(value, str) or not value.strip()):
                raise ValueError(f"{field_name} must be non-empty when supplied")
        if not isinstance(self.disposition, ReviewDisposition):
            raise TypeError("disposition must be ReviewDisposition")
        if self.disposition != ReviewDisposition.UNREVIEWED and not self.reviewer_ref:
            raise ValueError("reviewed dispositions require reviewer_ref")
        if not isinstance(self.detail_code, str):
            raise TypeError("detail_code must be a string")

    def payload(self) -> dict:
        """Return canonical JSON-compatible event data."""
        data = asdict(self)
        data["event_type"] = self.event_type.value
        data["disposition"] = self.disposition.value
        data["occurred_at_utc"] = self.occurred_at_utc.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
        for name in ("retrieval_ids", "incident_ids", "fixture_ids", "evidence_refs"):
            data[name] = list(data[name])
        return data


@dataclass(frozen=True, slots=True)
class AuditEntry:
    sequence: int
    event: AuditEvent
    previous_hash: str
    entry_hash: str


@dataclass(frozen=True, slots=True)
class IntegrityAuditLedger:
    """Immutable hash chain; append returns a new ledger without changing history."""

    entries: tuple[AuditEntry, ...] = ()

    def __post_init__(self) -> None:
        if not isinstance(self.entries, tuple):
            raise TypeError("entries must be a tuple")
        if not self.verify():
            raise ValueError("audit ledger hash chain is invalid")

    @staticmethod
    def _entry_hash(sequence: int, event: AuditEvent, previous_hash: str) -> str:
        body = {
            "sequence": sequence,
            "event": event.payload(),
            "previous_hash": previous_hash,
        }
        encoded = json.dumps(body, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
        return "sha256:" + hashlib.sha256(encoded).hexdigest()

    def append(self, event: AuditEvent) -> "IntegrityAuditLedger":
        """Append a unique event and return a new validated ledger value."""
        if not isinstance(event, AuditEvent):
            raise TypeError("event must be AuditEvent")
        if any(entry.event.event_id == event.event_id for entry in self.entries):
            raise ValueError("duplicate event_id")
        previous_hash = self.entries[-1].entry_hash if self.entries else "genesis"
        sequence = len(self.entries) + 1
        entry = AuditEntry(
            sequence=sequence,
            event=event,
            previous_hash=previous_hash,
            entry_hash=self._entry_hash(sequence, event, previous_hash),
        )
        return IntegrityAuditLedger(entries=self.entries + (entry,))

    def verify(self) -> bool:
        """Verify sequence, unique IDs, previous links and every entry digest."""
        seen: set[str] = set()
        previous_hash = "genesis"
        for expected_sequence, entry in enumerate(self.entries, start=1):
            if not isinstance(entry, AuditEntry) or not isinstance(entry.event, AuditEvent):
                return False
            if entry.sequence != expected_sequence or entry.previous_hash != previous_hash:
                return False
            if entry.event.event_id in seen:
                return False
            seen.add(entry.event.event_id)
            expected_hash = self._entry_hash(expected_sequence, entry.event, previous_hash)
            if entry.entry_hash != expected_hash:
                return False
            previous_hash = entry.entry_hash
        return True

    @property
    def head_hash(self) -> str:
        return self.entries[-1].entry_hash if self.entries else "genesis"

    def to_dict(self) -> dict:
        """Export a stable snapshot suitable for durable append-only persistence."""
        return {
            "schema_version": 1,
            "entry_count": len(self.entries),
            "head_hash": self.head_hash,
            "entries": [
                {
                    "sequence": entry.sequence,
                    "event": entry.event.payload(),
                    "previous_hash": entry.previous_hash,
                    "entry_hash": entry.entry_hash,
                }
                for entry in self.entries
            ],
            "append_only": True,
            "durable_storage_provided": False,
        }


def build_integrity_audit_ledger(events: Iterable[AuditEvent] = ()) -> IntegrityAuditLedger:
    """Build and validate a ledger in event order; duplicate IDs fail closed."""
    ledger = IntegrityAuditLedger()
    for event in events:
        ledger = ledger.append(event)
    return ledger

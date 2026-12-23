"""Chronology-ready binary market labels from canonical match observations.

This creates research labels only. It does not authenticate source claims, grant
licence rights, fit models, or change the market catalogue lifecycle.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Sequence

from omegaplus_engine.data.schema_v2 import CanonicalMatchV2
from omegaplus_engine.data.schema_v3 import CanonicalMatchV3
from omegaplus_engine.models.binary_market_targets import derive_binary_market_outcome


@dataclass(frozen=True, slots=True)
class BinaryMarketTargetRow:
    sport_id: str | None
    match_id: str
    market_id: str
    kickoff_utc: datetime
    outcome: bool
    upstream_source: str
    upstream_source_url: str
    upstream_licence: str
    retrieved_at_utc: datetime


@dataclass(frozen=True, slots=True)
class BinaryMarketTargetDataset:
    rows: tuple[BinaryMarketTargetRow, ...]
    input_match_count: int
    timestamped_match_count: int
    date_only_excluded_count: int
    market_ids: tuple[str, ...]


def build_binary_market_target_dataset(
    records: Sequence[CanonicalMatchV2 | CanonicalMatchV3],
    *,
    market_ids: Sequence[str],
    independently_settled_match_ids: Sequence[str | tuple[str, str]],
) -> BinaryMarketTargetDataset:
    """Build labelled rows only for externally adjudicated, timestamped results.

    Date-only rows are excluded because they cannot be placed safely into
    chronological evaluation folds. V2 rows use legacy match-ID settlement
    keys; v3 rows require composite (sport_id, match_id) keys from the
    independently governed settlement/adjudication pipeline. This builder
    does not infer finality from a score or retrieval timestamp. Source/licence
    metadata is carried through, not independently verified.
    """
    if not records:
        raise ValueError("records must not be empty")
    if any(not isinstance(record, (CanonicalMatchV2, CanonicalMatchV3)) for record in records):
        raise ValueError("records must contain only canonical v2 or v3 values")
    identities = [(getattr(record, "sport_id", None), record.match_id) for record in records]
    if len(set(identities)) != len(identities):
        raise ValueError("duplicate (sport_id, match_id) identities are not allowed")
    scopes_by_match_id: dict[str, str | None] = {}
    for sport_id, match_id in identities:
        if match_id in scopes_by_match_id and (
            sport_id is None or scopes_by_match_id[match_id] is None
        ):
            raise ValueError(
                "ambiguous match_id collision between scoped and unscoped records"
            )
        scopes_by_match_id.setdefault(match_id, sport_id)
    if any(getattr(record, "sport_id", None) not in (None, "football") for record in records):
        raise ValueError("current binary market target labels are football-only")

    requested = tuple(market_ids)
    if not requested or any(not isinstance(item, str) or not item.strip() for item in requested):
        raise ValueError("market_ids must contain non-empty market identifiers")
    if len(set(requested)) != len(requested):
        raise ValueError("market_ids must be unique")

    settled_keys = tuple(independently_settled_match_ids)
    for key in settled_keys:
        if isinstance(key, tuple):
            if len(key) != 2 or any(not isinstance(part, str) or not part.strip() for part in key):
                raise ValueError("composite settlement keys must be (sport_id, match_id) non-empty strings")
        elif not isinstance(key, str) or not key.strip():
            raise ValueError("settlement keys must be non-empty match IDs or (sport_id, match_id) tuples")
    if len(set(settled_keys)) != len(settled_keys):
        raise ValueError("independently_settled_match_ids must be unique")
    v3_match_ids = {
        record.match_id for record in records
        if isinstance(record, CanonicalMatchV3)
    }
    unscoped_v3_keys = {
        key for key in settled_keys
        if isinstance(key, str) and key in v3_match_ids
    }
    if unscoped_v3_keys:
        raise ValueError(
            "canonical v3 matches require composite settlement identity "
            "(sport_id, match_id); match-ID-only evidence is legacy-only"
        )
    input_keys = {
        (record.sport_id, record.match_id)
        if isinstance(record, CanonicalMatchV3) else record.match_id
        for record in records
    }
    unknown_settled_keys = set(settled_keys) - input_keys
    if unknown_settled_keys:
        raise ValueError("settlement evidence references unknown match IDs or identities")
    for record in records:
        expected_key = (
            (record.sport_id, record.match_id)
            if isinstance(record, CanonicalMatchV3) else record.match_id
        )
        if expected_key not in settled_keys and record.date_precision == "timestamp":
            raise ValueError(
                f"match {record.match_id} lacks independent settlement evidence "
                "for its canonical identity"
            )

    timestamped = []
    for record in records:
        if record.date_precision != "timestamp" or record.kickoff_utc is None:
            continue
        kickoff = record.kickoff_utc.astimezone(timezone.utc)
        retrieved = record.retrieved_at_utc.astimezone(timezone.utc)
        if retrieved < kickoff:
            raise ValueError(
                f"match {record.match_id} was retrieved before kickoff; "
                "a completed-score label cannot be treated as settled"
            )
        timestamped.append((record, kickoff, retrieved))

    rows = []
    for record, kickoff, retrieved in timestamped:
        for market_id in requested:
            outcome = derive_binary_market_outcome(
                market_id, record.home_goals, record.away_goals
            )
            rows.append(BinaryMarketTargetRow(
                sport_id=getattr(record, "sport_id", None),
                match_id=record.match_id,
                market_id=market_id,
                kickoff_utc=kickoff,
                outcome=outcome,
                upstream_source=record.upstream_source,
                upstream_source_url=record.upstream_source_url,
                upstream_licence=record.upstream_licence,
                retrieved_at_utc=retrieved,
            ))

    rows.sort(key=lambda row: (row.market_id, row.kickoff_utc, row.sport_id or "", row.match_id))
    return BinaryMarketTargetDataset(
        rows=tuple(rows),
        input_match_count=len(records),
        timestamped_match_count=len(timestamped),
        date_only_excluded_count=len(records) - len(timestamped),
        market_ids=requested,
    )

"""Chronology-ready binary market labels from canonical match observations.

This creates research labels only. It does not authenticate source claims, grant
licence rights, fit models, or change the market catalogue lifecycle.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Sequence

from omegaplus_engine.data.schema_v2 import CanonicalMatchV2
from omegaplus_engine.models.binary_market_targets import derive_binary_market_outcome


@dataclass(frozen=True, slots=True)
class BinaryMarketTargetRow:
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
    records: Sequence[CanonicalMatchV2],
    *,
    market_ids: Sequence[str],
) -> BinaryMarketTargetDataset:
    """Build one labelled row per timestamped match and requested binary market.

    Date-only rows are excluded because they cannot be placed safely into
    chronological evaluation folds. Every included result must have been
    retrieved no earlier than its recorded kickoff. Source/licence fields are
    carried through unchanged as provenance metadata, not independently verified.
    """
    if not records:
        raise ValueError("records must not be empty")
    if any(not isinstance(record, CanonicalMatchV2) for record in records):
        raise ValueError("records must contain only CanonicalMatchV2 values")
    if len({record.match_id for record in records}) != len(records):
        raise ValueError("duplicate match_id values are not allowed")

    requested = tuple(market_ids)
    if not requested or any(not isinstance(item, str) or not item.strip() for item in requested):
        raise ValueError("market_ids must contain non-empty market identifiers")
    if len(set(requested)) != len(requested):
        raise ValueError("market_ids must be unique")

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
                match_id=record.match_id,
                market_id=market_id,
                kickoff_utc=kickoff,
                outcome=outcome,
                upstream_source=record.upstream_source,
                upstream_source_url=record.upstream_source_url,
                upstream_licence=record.upstream_licence,
                retrieved_at_utc=retrieved,
            ))

    rows.sort(key=lambda row: (row.market_id, row.kickoff_utc, row.match_id))
    return BinaryMarketTargetDataset(
        rows=tuple(rows),
        input_match_count=len(records),
        timestamped_match_count=len(timestamped),
        date_only_excluded_count=len(records) - len(timestamped),
        market_ids=requested,
    )

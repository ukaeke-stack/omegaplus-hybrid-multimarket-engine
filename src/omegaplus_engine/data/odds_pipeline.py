"""Registry-gated import pipeline for timestamped bookmaker odds snapshots."""
from __future__ import annotations

import csv
from datetime import datetime, timezone
import json
from pathlib import Path
from typing import Iterable, Mapping

from omegaplus_engine.data.event_crosswalk import (
    build_event_crosswalk,
    remap_market_quotes_to_canonical_ids,
    write_event_crosswalk_csv,
)
from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.data.schema_v2 import CanonicalMatchV2
from omegaplus_engine.data.manifest import sha256_file
from omegaplus_engine.data.market_odds import MarketQuote
from omegaplus_engine.data.source_registry import load_source_registry


def import_registered_odds_snapshot(
    adapter,
    registry_path: str | Path,
    output_dir: str | Path,
    *,
    canonical_matches: Iterable[MatchRecord | CanonicalMatchV2] | None = None,
    team_aliases: Mapping[str, str] | None = None,
) -> tuple[int, Path, Path]:
    """Persist normalized quotes and an integrity manifest for one raw snapshot."""
    registry = load_source_registry(registry_path)
    source = registry.get(adapter.source_id)
    if source is None:
        raise ValueError(f"source_id is not registered: {adapter.source_id}")
    if not source.enabled:
        raise ValueError(f"source is disabled: {adapter.source_id}")
    quotes = adapter.fetch_quotes()
    if not adapter.path.is_file():
        raise ValueError("adapter must expose its cached raw response file")
    if not quotes:
        raise ValueError("adapter returned no market quotes")
    if any(not isinstance(quote, MarketQuote) for quote in quotes):
        raise ValueError("adapter returned a non-MarketQuote record")
    if any(quote.source != source.source_id for quote in quotes):
        raise ValueError("adapter returned quotes with mismatched source provenance")

    crosswalk_path = None
    crosswalk_result = None
    if canonical_matches is not None:
        crosswalk_result = build_event_crosswalk(
            adapter.fetch_events(),
            canonical_matches,
            team_aliases=team_aliases,
            require_complete=True,
        )
        quotes = remap_market_quotes_to_canonical_ids(
            quotes, crosswalk_result, require_all=True
        )

    destination = Path(output_dir)
    destination.mkdir(parents=True, exist_ok=True)
    quotes_path = destination / "normalized-market-quotes.csv"
    fields = [
        "match_id", "source", "bookmaker", "market", "selection", "period",
        "line", "decimal_odds", "quote_phase", "quoted_at_utc", "retrieved_at_utc",
    ]
    with quotes_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for quote in quotes:
            writer.writerow({
                "match_id": quote.match_id,
                "source": quote.source,
                "bookmaker": quote.bookmaker,
                "market": quote.market,
                "selection": quote.selection,
                "period": quote.period,
                "line": "" if quote.line is None else str(quote.line),
                "decimal_odds": str(quote.decimal_odds),
                "quote_phase": quote.quote_phase,
                "quoted_at_utc": quote.quoted_at_utc.isoformat().replace("+00:00", "Z"),
                "retrieved_at_utc": quote.retrieved_at_utc.isoformat().replace("+00:00", "Z"),
            })

    if crosswalk_result is not None:
        crosswalk_path = write_event_crosswalk_csv(
            crosswalk_result, destination / "event-crosswalk.csv"
        )

    manifest = {
        "manifest_version": 1,
        "artifact_type": "historical_market_odds_snapshot",
        "source_id": source.source_id,
        "provider_name": source.provider_name,
        "request_url": adapter.request_url,
        "requested_snapshot_at_utc": adapter.requested_at.isoformat().replace("+00:00", "Z"),
        "returned_snapshot_timestamps_utc": sorted({
            quote.quoted_at_utc.isoformat().replace("+00:00", "Z")
            for quote in quotes
        }),
        "sport": adapter.sport,
        "regions": adapter.regions,
        "markets_requested": adapter.markets,
        "raw_response_file": adapter.path.name,
        "raw_response_sha256": sha256_file(adapter.path),
        "normalized_quotes_file": quotes_path.name,
        "normalized_quotes_sha256": sha256_file(quotes_path),
        "quote_count": len(quotes),
        "match_count": len({quote.match_id for quote in quotes}),
        "canonical_crosswalk_file": (
            crosswalk_path.name if crosswalk_path is not None else None
        ),
        "canonical_crosswalk_sha256": (
            sha256_file(crosswalk_path) if crosswalk_path is not None else None
        ),
        "crosswalk_match_count": (
            len(crosswalk_result.mapped) if crosswalk_result is not None else None
        ),
        "bookmakers": sorted({quote.bookmaker for quote in quotes}),
        "markets": sorted({quote.market for quote in quotes}),
        "imported_at_utc": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
    }
    manifest_path = destination / "odds-manifest.json"
    manifest_path.write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + chr(10),
        encoding="utf-8",
    )
    return len(quotes), quotes_path, manifest_path

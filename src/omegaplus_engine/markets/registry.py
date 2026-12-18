"""Durable registry for discovered canonical market contracts."""
from __future__ import annotations

from contextlib import closing
from datetime import datetime

import json
import sqlite3
from pathlib import Path
from .discovery import DiscoveredMarket, ProviderMarketOffer


class MarketDiscoveryRegistry:
    def __init__(self, database_path: str | Path) -> None:
        self.path = str(database_path)
        if self.path == ":memory:":
            raise ValueError("durable file-backed SQLite storage is required")
        with closing(self._connect()) as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS discovered_markets (
                    contract_id TEXT PRIMARY KEY,
                    canonical_contract TEXT NOT NULL,
                    score REAL NOT NULL,
                    eligible INTEGER NOT NULL,
                    rejection_reasons_json TEXT NOT NULL,
                    offers_json TEXT NOT NULL,
                    first_seen_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    last_seen_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE IF NOT EXISTS training_dispatch_queue (
                    contract_id TEXT PRIMARY KEY,
                    status TEXT NOT NULL DEFAULT 'pending',
                    attempts INTEGER NOT NULL DEFAULT 0,
                    last_error TEXT,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY(contract_id) REFERENCES discovered_markets(contract_id)
                );
            """)

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path, timeout=10, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("PRAGMA synchronous=FULL")
        return db

    def record(self, discoveries: tuple[DiscoveredMarket, ...]) -> None:
        with closing(self._connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            for item in discoveries:
                offers = []
                for offer in item.offers:
                    offers.append({
                        "provider": offer.provider,
                        "external_market_id": offer.external_market_id,
                        "event_scope": offer.event_scope,
                        "family": offer.family,
                        "selection_schema": list(offer.selection_schema),
                        "line": offer.line,
                        "period": offer.period,
                        "settlement_rules": offer.settlement_rules,
                        "source_authorized": offer.source_authorized,
                        "data_coverage": offer.data_coverage,
                        "settlement_reliability": offer.settlement_reliability,
                        "sample_size": offer.sample_size,
                        "source_quality": offer.source_quality,
                        "competition_coverage": offer.competition_coverage,
                        "usefulness": offer.usefulness,
                        "resource_cost": offer.resource_cost,
                        "source_observed_at": (
                            offer.source_observed_at.isoformat()
                            if offer.source_observed_at is not None else None
                        ),
                    })
                db.execute(
                    """INSERT INTO discovered_markets
                       (contract_id,canonical_contract,score,eligible,rejection_reasons_json,offers_json)
                       VALUES(?,?,?,?,?,?)
                       ON CONFLICT(contract_id) DO UPDATE SET
                       canonical_contract=excluded.canonical_contract,
                       score=excluded.score, eligible=excluded.eligible,
                       rejection_reasons_json=excluded.rejection_reasons_json,
                       offers_json=excluded.offers_json,last_seen_at=CURRENT_TIMESTAMP""",
                    (
                        item.contract_id, item.canonical_contract, item.score,
                        int(item.eligible),
                        json.dumps(item.rejection_reasons, separators=(",", ":")),
                        json.dumps(offers, sort_keys=True, separators=(",", ":")),
                    ),
                )
            db.commit()

    def enqueue_training(self, contract_ids: tuple[str, ...]) -> tuple[str, ...]:
        """Insert eligible contract IDs once; return only newly queued IDs."""
        created: list[str] = []
        with closing(self._connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            for contract_id in contract_ids:
                eligible = db.execute(
                    "SELECT eligible FROM discovered_markets WHERE contract_id=?",
                    (contract_id,),
                ).fetchone()
                if eligible is None or not eligible["eligible"]:
                    continue
                cursor = db.execute(
                    "INSERT OR IGNORE INTO training_dispatch_queue(contract_id) VALUES(?)",
                    (contract_id,),
                )
                if cursor.rowcount == 1:
                    created.append(contract_id)
            db.commit()
        return tuple(created)

    def pending_training(self, *, limit: int = 100) -> tuple[str, ...]:
        if limit < 1:
            raise ValueError("limit must be positive")
        with closing(self._connect()) as db:
            rows = db.execute(
                """SELECT contract_id FROM training_dispatch_queue
                   WHERE status='pending' ORDER BY created_at,contract_id LIMIT ?""",
                (limit,),
            ).fetchall()
        return tuple(row["contract_id"] for row in rows)

    def pending_training_markets(self, *, limit: int = 100) -> tuple[DiscoveredMarket, ...]:
        """Rehydrate queued contracts from durable snapshots, independent of a new poll.

        Legacy/incomplete snapshots are skipped until a fresh discovery rewrites them;
        the queue entry remains pending and is never dispatched from partial metadata.
        """
        if limit < 1:
            raise ValueError("limit must be positive")
        with closing(self._connect()) as db:
            rows = db.execute(
                """SELECT m.* FROM training_dispatch_queue q
                   JOIN discovered_markets m USING(contract_id)
                   WHERE q.status='pending' ORDER BY q.created_at,q.contract_id""",
            ).fetchall()
        restored: list[DiscoveredMarket] = []
        required = {
            "provider", "external_market_id", "event_scope", "family",
            "selection_schema", "period", "settlement_rules", "source_authorized",
            "data_coverage", "settlement_reliability", "sample_size",
            "source_quality", "competition_coverage", "usefulness", "resource_cost",
        }
        for row in rows:
            if len(restored) >= limit:
                break
            try:
                raw_offers = json.loads(row["offers_json"])
                if (
                    not isinstance(raw_offers, list)
                    or not raw_offers
                    or any(not isinstance(offer, dict) or not required.issubset(offer)
                           for offer in raw_offers)
                ):
                    continue
                offers = []
                for raw in raw_offers:
                    observed = raw.get("source_observed_at")
                    offers.append(ProviderMarketOffer(
                        provider=raw["provider"],
                        external_market_id=raw["external_market_id"],
                        event_scope=raw["event_scope"],
                        family=raw["family"],
                        selection_schema=tuple(raw["selection_schema"]),
                        line=raw.get("line"),
                        period=raw["period"],
                        settlement_rules=raw["settlement_rules"],
                        source_authorized=raw["source_authorized"],
                        data_coverage=raw["data_coverage"],
                        settlement_reliability=raw["settlement_reliability"],
                        sample_size=raw["sample_size"],
                        source_quality=raw["source_quality"],
                        competition_coverage=raw["competition_coverage"],
                        usefulness=raw["usefulness"],
                        resource_cost=raw["resource_cost"],
                        source_observed_at=datetime.fromisoformat(observed) if observed else None,
                    ))
                restored.append(DiscoveredMarket(
                    contract_id=row["contract_id"],
                    canonical_contract=row["canonical_contract"],
                    offers=tuple(offers),
                    score=row["score"],
                    eligible=bool(row["eligible"]),
                    rejection_reasons=tuple(json.loads(row["rejection_reasons_json"])),
                ))
            except (KeyError, TypeError, ValueError, json.JSONDecodeError):
                # Corrupt or incompatible snapshots remain pending for operator review;
                # never dispatch partial metadata or let one bad row starve later jobs.
                continue
        return tuple(restored)

    def mark_training_dispatched(self, contract_id: str) -> bool:
        with closing(self._connect()) as db:
            cursor = db.execute(
                """UPDATE training_dispatch_queue
                   SET status='dispatched',attempts=attempts+1,last_error=NULL,
                       updated_at=CURRENT_TIMESTAMP
                   WHERE contract_id=? AND status='pending'""",
                (contract_id,),
            )
        return cursor.rowcount == 1

    def record_training_dispatch_failure(self, contract_id: str, error: str) -> None:
        safe_error = error[:500]
        with closing(self._connect()) as db:
            db.execute(
                """UPDATE training_dispatch_queue
                   SET attempts=attempts+1,last_error=?,updated_at=CURRENT_TIMESTAMP
                   WHERE contract_id=? AND status='pending'""",
                (safe_error, contract_id),
            )

    def list_markets(self, *, eligible_only: bool = False) -> tuple[dict, ...]:
        query = "SELECT * FROM discovered_markets"
        if eligible_only:
            query += " WHERE eligible=1"
        query += " ORDER BY eligible DESC, score DESC, contract_id"
        with closing(self._connect()) as db:
            rows = db.execute(query).fetchall()
        return tuple({
            "contract_id": row["contract_id"],
            "canonical_contract": row["canonical_contract"],
            "score": row["score"],
            "eligible": bool(row["eligible"]),
            "rejection_reasons": tuple(json.loads(row["rejection_reasons_json"])),
            "offers": tuple(json.loads(row["offers_json"])),
        } for row in rows)

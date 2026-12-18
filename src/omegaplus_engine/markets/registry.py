"""Durable registry for discovered canonical market contracts."""
from __future__ import annotations

from contextlib import closing

import json
import sqlite3
from pathlib import Path
from .discovery import DiscoveredMarket


class MarketDiscoveryRegistry:
    def __init__(self, database_path: str | Path) -> None:
        self.path = str(database_path)
        if self.path == ":memory:":
            raise ValueError("durable file-backed SQLite storage is required")
        with closing(self._connect()) as db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS discovered_markets (
                    contract_id TEXT PRIMARY KEY,
                    canonical_contract TEXT NOT NULL,
                    score REAL NOT NULL,
                    eligible INTEGER NOT NULL,
                    rejection_reasons_json TEXT NOT NULL,
                    offers_json TEXT NOT NULL,
                    first_seen_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    last_seen_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                )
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
                        "source_authorized": offer.source_authorized,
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

"""Append-only prospective Over 2.5 shadow forecast and settlement ledger.

This records forecasts and later outcome evidence. It does not fetch fixtures,
verify external publishers, execute bets, or claim live shadow operation.
"""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import sqlite3
import threading
from typing import Any
from urllib.parse import urlparse


def _utc(value: datetime, name: str) -> str:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name} must be timezone-aware")
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _digest(value: str, name: str) -> str:
    if not isinstance(value, str) or len(value) != 64 or any(c not in "0123456789abcdef" for c in value):
        raise ValueError(f"{name} must be a lowercase SHA-256 digest")
    return value


class Over25ShadowLedger:
    """Persist forecasts before kickoff and one later settlement per fixture."""

    def __init__(self, database: str | Path = ":memory:") -> None:
        self._db = sqlite3.connect(str(database), check_same_thread=False, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA foreign_keys = ON")
        self._lock = threading.RLock()
        self._db.executescript("""
            CREATE TABLE IF NOT EXISTS shadow_forecasts (
                forecast_id TEXT PRIMARY KEY, fixture_id TEXT NOT NULL UNIQUE,
                competition_id TEXT NOT NULL, kickoff_utc TEXT NOT NULL,
                issued_at_utc TEXT NOT NULL, over25_probability REAL NOT NULL,
                model_sha256 TEXT NOT NULL, dataset_sha256 TEXT NOT NULL,
                forecast_json TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS shadow_settlements (
                settlement_id TEXT PRIMARY KEY,
                forecast_id TEXT NOT NULL UNIQUE REFERENCES shadow_forecasts(forecast_id),
                settled_at_utc TEXT NOT NULL, over25_result INTEGER NOT NULL CHECK(over25_result IN (0,1)),
                result_source_url TEXT NOT NULL, publisher TEXT NOT NULL,
                settlement_json TEXT NOT NULL
            );
            CREATE TRIGGER IF NOT EXISTS shadow_forecasts_no_update BEFORE UPDATE ON shadow_forecasts
                BEGIN SELECT RAISE(ABORT, 'shadow forecasts are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS shadow_forecasts_no_delete BEFORE DELETE ON shadow_forecasts
                BEGIN SELECT RAISE(ABORT, 'shadow forecasts are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS shadow_settlements_no_update BEFORE UPDATE ON shadow_settlements
                BEGIN SELECT RAISE(ABORT, 'shadow settlements are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS shadow_settlements_no_delete BEFORE DELETE ON shadow_settlements
                BEGIN SELECT RAISE(ABORT, 'shadow settlements are append-only'); END;
        """)

    def close(self) -> None:
        with self._lock:
            self._db.close()

    def record_forecast(
        self, *, fixture_id: str, competition_id: str, kickoff_utc: datetime,
        issued_at_utc: datetime, over25_probability: float,
        model_sha256: str, dataset_sha256: str,
    ) -> str:
        if not isinstance(fixture_id, str) or not fixture_id.strip():
            raise ValueError("fixture_id must be non-empty")
        if not isinstance(competition_id, str) or not competition_id.strip():
            raise ValueError("competition_id must be non-empty")
        kickoff, issued = _utc(kickoff_utc, "kickoff_utc"), _utc(issued_at_utc, "issued_at_utc")
        if issued >= kickoff:
            raise ValueError("shadow forecast must be issued before kickoff")
        if isinstance(over25_probability, bool) or not isinstance(over25_probability, (int, float)):
            raise ValueError("over25_probability must be finite and between 0 and 1")
        probability = float(over25_probability)
        if not math.isfinite(probability) or not 0 <= probability <= 1:
            raise ValueError("over25_probability must be finite and between 0 and 1")
        model = _digest(model_sha256, "model_sha256")
        dataset = _digest(dataset_sha256, "dataset_sha256")
        payload = {"fixture_id": fixture_id.strip(), "competition_id": competition_id.strip(),
                   "kickoff_utc": kickoff, "issued_at_utc": issued,
                   "over25_probability": probability, "model_sha256": model,
                   "dataset_sha256": dataset, "market": "over_2_5_goals"}
        encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)
        forecast_id = "shadow_" + hashlib.sha256(encoded.encode("utf-8")).hexdigest()[:24]
        with self._lock:
            try:
                self._db.execute(
                    "INSERT INTO shadow_forecasts VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (forecast_id, payload["fixture_id"], payload["competition_id"], kickoff,
                     issued, probability, model, dataset, encoded),
                )
            except sqlite3.IntegrityError as exc:
                raise ValueError("fixture already has a shadow forecast; forecasts cannot be overwritten") from exc
        return forecast_id

    def get_forecast(self, forecast_id: str) -> dict[str, Any]:
        """Return immutable forecast metadata for downstream evidence binding."""
        with self._lock:
            row = self._db.execute(
                "SELECT forecast_json FROM shadow_forecasts WHERE forecast_id = ?",
                (forecast_id,),
            ).fetchone()
        if row is None:
            raise KeyError(f"unknown forecast_id: {forecast_id}")
        return json.loads(row["forecast_json"])

    def get_forecast_for_fixture(self, fixture_id: str) -> dict[str, Any] | None:
        """Find an existing immutable forecast so interrupted executions can recover."""
        if not isinstance(fixture_id, str) or not fixture_id.strip():
            raise ValueError("fixture_id must be non-empty")
        with self._lock:
            row = self._db.execute(
                "SELECT forecast_id, forecast_json FROM shadow_forecasts WHERE fixture_id=?",
                (fixture_id,),
            ).fetchone()
        if row is None:
            return None
        return {"forecast_id": row["forecast_id"], **json.loads(row["forecast_json"])}

    def settle(
        self, forecast_id: str, *, settled_at_utc: datetime, over25_result: int,
        result_source_url: str, publisher: str,
    ) -> str:
        settled = _utc(settled_at_utc, "settled_at_utc")
        if isinstance(over25_result, bool) or over25_result not in (0, 1):
            raise ValueError("over25_result must be 0 or 1")
        parsed = urlparse(result_source_url if isinstance(result_source_url, str) else "")
        if parsed.scheme != "https" or not parsed.netloc or parsed.username or parsed.password:
            raise ValueError("result_source_url must be an HTTPS URL")
        if not isinstance(publisher, str) or not publisher.strip():
            raise ValueError("publisher must be non-empty")
        with self._lock:
            row = self._db.execute(
                "SELECT kickoff_utc FROM shadow_forecasts WHERE forecast_id = ?", (forecast_id,)
            ).fetchone()
            if row is None:
                raise KeyError(f"unknown forecast_id: {forecast_id}")
            if settled <= row["kickoff_utc"]:
                raise ValueError("settlement must be recorded after fixture kickoff")
            payload = {"forecast_id": forecast_id, "settled_at_utc": settled,
                       "over25_result": int(over25_result), "result_source_url": result_source_url,
                       "publisher": publisher.strip()}
            encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)
            settlement_id = "settlement_" + hashlib.sha256(encoded.encode("utf-8")).hexdigest()[:24]
            try:
                self._db.execute(
                    "INSERT INTO shadow_settlements VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (settlement_id, forecast_id, settled, int(over25_result),
                     result_source_url, publisher.strip(), encoded),
                )
            except sqlite3.IntegrityError as exc:
                raise ValueError("forecast already settled; settlement is immutable") from exc
        return settlement_id

    def summary(self) -> dict[str, Any]:
        with self._lock:
            rows = self._db.execute("""
                SELECT f.over25_probability, s.over25_result
                FROM shadow_forecasts f JOIN shadow_settlements s USING (forecast_id)
                ORDER BY f.kickoff_utc, f.fixture_id
            """).fetchall()
            pending = self._db.execute("""
                SELECT COUNT(*) FROM shadow_forecasts f
                LEFT JOIN shadow_settlements s USING (forecast_id)
                WHERE s.forecast_id IS NULL
            """).fetchone()[0]
        if not rows:
            return {"settled_fixtures": 0, "pending_fixtures": pending,
                    "brier_score": None, "log_loss": None}
        eps = 1e-15
        brier = sum((row["over25_probability"] - row["over25_result"]) ** 2 for row in rows) / len(rows)
        logloss = -sum(
            y * math.log(max(eps, p)) + (1 - y) * math.log(max(eps, 1 - p))
            for p, y in ((row["over25_probability"], row["over25_result"]) for row in rows)
        ) / len(rows)
        return {"settled_fixtures": len(rows), "pending_fixtures": pending,
                "brier_score": brier, "log_loss": logloss,
                "status": "descriptive_shadow_results_not_promotion_evidence"}

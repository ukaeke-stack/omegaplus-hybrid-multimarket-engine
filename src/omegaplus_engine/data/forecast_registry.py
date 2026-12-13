"""SQLite-backed append-only registry for shadow market forecasts.

This is a local persistence adapter, not a production database service. Forecast
rows and lifecycle events are immutable; corrections are represented by new
event records and never rewrite the original probabilities.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Mapping
import math

from omegaplus_engine.markets.catalog import get_market


def _utc(value: Any, field: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    return value.astimezone(timezone.utc)


def _json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _identity(*parts: str) -> str:
    return hashlib.sha256("\x1f".join(parts).encode("utf-8")).hexdigest()


class ForecastRegistry:
    """Append-only SQLite registry with idempotent forecast insertion."""

    def __init__(self, database: str | Path):
        self.database = str(database)
        self._memory_anchor: sqlite3.Connection | None = None
        if self.database == ":memory:":
            # A plain SQLite :memory: database belongs to one connection. This
            # registry opens short-lived connections per operation, so use a
            # unique shared-cache URI and retain an anchor for its lifetime.
            self.database = f"file:omegaplus_registry_{uuid.uuid4().hex}?mode=memory&cache=shared"
            self._memory_anchor = sqlite3.connect(self.database, uri=True)
        else:
            Path(self.database).parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as connection:
            connection.executescript("""
                PRAGMA foreign_keys = ON;
                CREATE TABLE IF NOT EXISTS forecast_records (
                    forecast_id TEXT PRIMARY KEY,
                    fixture_id TEXT NOT NULL,
                    market_id TEXT NOT NULL,
                    model_version TEXT NOT NULL,
                    generated_at_utc TEXT NOT NULL,
                    kickoff_utc TEXT NOT NULL,
                    outcomes_json TEXT NOT NULL,
                    raw_probabilities_json TEXT NOT NULL,
                    probabilities_json TEXT NOT NULL,
                    calibration_applied INTEGER NOT NULL CHECK (calibration_applied IN (0,1)),
                    readiness_status TEXT NOT NULL CHECK (readiness_status = 'shadow_candidate'),
                    production_eligible INTEGER NOT NULL CHECK (production_eligible = 0),
                    model_metadata_json TEXT NOT NULL,
                    created_at_utc TEXT NOT NULL,
                    UNIQUE(fixture_id, market_id, model_version, generated_at_utc)
                );
                CREATE TABLE IF NOT EXISTS forecast_events (
                    event_id TEXT PRIMARY KEY,
                    forecast_id TEXT NOT NULL REFERENCES forecast_records(forecast_id),
                    event_type TEXT NOT NULL CHECK (event_type IN ('shadowed','settled','voided')),
                    occurred_at_utc TEXT NOT NULL,
                    payload_json TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_forecast_fixture_market
                    ON forecast_records(fixture_id, market_id, generated_at_utc);
                CREATE INDEX IF NOT EXISTS idx_forecast_events
                    ON forecast_events(forecast_id, occurred_at_utc);
                CREATE TABLE IF NOT EXISTS forecast_quote_snapshots (
                    snapshot_id TEXT PRIMARY KEY,
                    forecast_id TEXT NOT NULL REFERENCES forecast_records(forecast_id),
                    source TEXT NOT NULL,
                    bookmaker TEXT NOT NULL,
                    market_id TEXT NOT NULL,
                    period TEXT NOT NULL,
                    line_text TEXT,
                    quote_phase TEXT NOT NULL,
                    quoted_at_utc TEXT NOT NULL,
                    retrieved_at_utc TEXT NOT NULL,
                    selections_json TEXT NOT NULL,
                    odds_json TEXT NOT NULL,
                    UNIQUE(forecast_id, source, bookmaker, market_id, period, line_text, quote_phase, quoted_at_utc)
                );
                CREATE TABLE IF NOT EXISTS result_versions (
                    result_version_id TEXT PRIMARY KEY,
                    fixture_id TEXT NOT NULL,
                    settlement_source TEXT NOT NULL,
                    settlement_record_id TEXT NOT NULL,
                    revision INTEGER NOT NULL CHECK (revision > 0),
                    correction_of TEXT REFERENCES result_versions(result_version_id),
                    settled_at_utc TEXT NOT NULL,
                    full_time_home_goals INTEGER NOT NULL CHECK (full_time_home_goals >= 0),
                    full_time_away_goals INTEGER NOT NULL CHECK (full_time_away_goals >= 0),
                    first_half_home_goals INTEGER NOT NULL CHECK (first_half_home_goals >= 0),
                    first_half_away_goals INTEGER NOT NULL CHECK (first_half_away_goals >= 0),
                    source_verified INTEGER NOT NULL CHECK (source_verified IN (0,1)),
                    evidence_ref TEXT NOT NULL,
                    UNIQUE(fixture_id, settlement_source, settlement_record_id, revision)
                );
                CREATE TABLE IF NOT EXISTS forecast_settlements (
                    settlement_id TEXT PRIMARY KEY,
                    forecast_id TEXT NOT NULL REFERENCES forecast_records(forecast_id),
                    result_version_id TEXT NOT NULL REFERENCES result_versions(result_version_id),
                    quote_snapshot_id TEXT NOT NULL REFERENCES forecast_quote_snapshots(snapshot_id),
                    winning_selection TEXT NOT NULL,
                    settlement_type TEXT NOT NULL,
                    settled_at_utc TEXT NOT NULL,
                    created_at_utc TEXT NOT NULL,
                    UNIQUE(forecast_id, result_version_id)
                );
                CREATE INDEX IF NOT EXISTS idx_result_versions_fixture
                    ON result_versions(fixture_id, settled_at_utc);
                CREATE INDEX IF NOT EXISTS idx_forecast_settlements_forecast
                    ON forecast_settlements(forecast_id, created_at_utc);
            """)

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.database, uri=self.database.startswith("file:"))
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        return connection

    def register_bundle(
        self, bundle: Mapping[str, Any], *, model_version: str,
        kickoff_utc: datetime,
    ) -> tuple[str, ...]:
        """Persist every eligible market in a shadow bundle; exact retries are safe."""
        if not isinstance(bundle, Mapping) or not isinstance(bundle.get("fixture"), Mapping):
            raise ValueError("bundle must contain fixture metadata")
        if bundle.get("production_approved") is not False:
            raise ValueError("production-approved bundles are not accepted by the shadow registry")
        if not isinstance(model_version, str) or not model_version.strip():
            raise ValueError("model_version must be non-empty")
        fixture_id = bundle["fixture"].get("fixture_id")
        if not isinstance(fixture_id, str) or not fixture_id.strip():
            raise ValueError("fixture.fixture_id must be non-empty")
        generated = _utc(datetime.fromisoformat(str(bundle.get("generated_at_utc"))), "generated_at_utc")
        kickoff = _utc(kickoff_utc, "kickoff_utc")
        if generated >= kickoff:
            raise ValueError("forecast generation must precede fixture kickoff")
        forecasts = bundle.get("forecasts")
        if not isinstance(forecasts, Mapping):
            raise ValueError("bundle.forecasts must be a mapping")
        metadata = bundle.get("model_metadata", {})
        if not isinstance(metadata, Mapping):
            raise ValueError("model_metadata must be a mapping")
        created = datetime.now(timezone.utc).isoformat()
        ids: list[str] = []
        with self._connect() as connection:
            for market_id, forecast in forecasts.items():
                if not isinstance(market_id, str) or not market_id.strip() or not isinstance(forecast, Mapping):
                    raise ValueError("each forecast requires a market ID and mapping")
                if forecast.get("readiness_status") != "shadow_candidate" or forecast.get("production_eligible") is not False:
                    raise ValueError(f"{market_id}: only non-production shadow candidates may be stored")
                market = get_market(market_id)
                if market.status != "research":
                    raise ValueError(f"{market_id}: catalogue market is not enabled for forecast generation")
                outcomes = forecast.get("outcomes")
                raw = forecast.get("raw_probabilities")
                calibrated = forecast.get("probabilities")
                if not isinstance(outcomes, list) or tuple(outcomes) != market.outcomes:
                    raise ValueError(f"{market_id}: outcomes must exactly match the ordered market catalogue")
                for name, distribution in (("raw_probabilities", raw), ("probabilities", calibrated)):
                    if not isinstance(distribution, Mapping) or set(distribution) != set(market.outcomes):
                        raise ValueError(f"{market_id}: {name} must match the complete catalogue outcome universe")
                    values = list(distribution.values())
                    if any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or not 0 <= v <= 1 for v in values):
                        raise ValueError(f"{market_id}: {name} contains an invalid probability")
                    if market.probability_kind in {"binary", "categorical"} and abs(sum(values) - 1.0) > 1e-6:
                        raise ValueError(f"{market_id}: {name} must sum to one")
                generated_text = generated.isoformat()
                forecast_id = _identity(fixture_id, market_id, model_version, generated_text)
                row = (
                    forecast_id, fixture_id, market_id, model_version, generated_text,
                    kickoff.isoformat(), _json(outcomes), _json(raw), _json(calibrated),
                    int(bool(forecast.get("calibration_applied"))), "shadow_candidate", 0,
                    _json(dict(metadata)), created,
                )
                existing = connection.execute(
                    "SELECT * FROM forecast_records WHERE forecast_id = ?", (forecast_id,)
                ).fetchone()
                if existing is not None:
                    expected = row[:13]
                    actual = tuple(existing[key] for key in (
                        "forecast_id","fixture_id","market_id","model_version","generated_at_utc",
                        "kickoff_utc","outcomes_json","raw_probabilities_json","probabilities_json",
                        "calibration_applied","readiness_status","production_eligible","model_metadata_json"
                    ))
                    if actual != expected:
                        raise ValueError("forecast identity collision with different immutable content")
                else:
                    connection.execute("""
                        INSERT INTO forecast_records (
                            forecast_id,fixture_id,market_id,model_version,generated_at_utc,
                            kickoff_utc,outcomes_json,raw_probabilities_json,probabilities_json,
                            calibration_applied,readiness_status,production_eligible,
                            model_metadata_json,created_at_utc
                        ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                    """, row)
                ids.append(forecast_id)
        return tuple(ids)

    def attach_quote_snapshot(
        self, forecast_id: str, quotes: Any, *, expected_selections: list[str] | tuple[str, ...],
    ) -> str:
        """Persist one complete, exact bookmaker snapshot available at forecast time."""
        from omegaplus_engine.data.market_odds import MarketQuote

        rows = tuple(quotes)
        expected = tuple(expected_selections)
        if len(expected) < 2 or len(set(expected)) != len(expected):
            raise ValueError("expected_selections must contain at least two unique outcomes")
        if len(rows) != len(expected) or any(not isinstance(row, MarketQuote) for row in rows):
            raise ValueError("quotes must contain exactly one MarketQuote per expected selection")
        first = rows[0]
        identity = (
            first.match_id, first.source, first.bookmaker, first.market, first.period,
            first.line, first.quote_phase, first.quoted_at_utc,
        )
        if any((
            row.match_id, row.source, row.bookmaker, row.market, row.period,
            row.line, row.quote_phase, row.quoted_at_utc,
        ) != identity for row in rows):
            raise ValueError("all quotes must belong to one exact bookmaker snapshot")
        selections = [row.selection for row in rows]
        if len(set(selections)) != len(selections) or set(selections) != set(expected):
            raise ValueError("quote snapshot must match the exact expected selection set")
        if first.quote_phase == "in_play":
            raise ValueError("in-play quote snapshots cannot be linked to pre-match forecasts")
        if any(row.retrieved_at_utc != first.retrieved_at_utc for row in rows):
            raise ValueError("all selections must share one retrieval timestamp")
        with self._connect() as connection:
            record = connection.execute(
                "SELECT fixture_id,market_id,generated_at_utc FROM forecast_records WHERE forecast_id = ?",
                (forecast_id,),
            ).fetchone()
            if record is None:
                raise KeyError(f"unknown forecast_id: {forecast_id}")
            if record["fixture_id"] != first.match_id or record["market_id"] != first.market:
                raise ValueError("quote snapshot fixture and market must match the forecast")
            catalogue_market = get_market(record["market_id"])
            if catalogue_market.status != "research" or set(expected) != set(catalogue_market.outcomes):
                raise ValueError("expected quote selections must match the enabled market catalogue")
            decision = datetime.fromisoformat(record["generated_at_utc"])
            quoted = _utc(first.quoted_at_utc, "quoted_at_utc")
            retrieved = _utc(first.retrieved_at_utc, "retrieved_at_utc")
            if quoted > decision or retrieved > decision:
                raise ValueError("quote snapshot was not fully available at forecast generation time")
            line_text = str(first.line) if first.line is not None else None
            snapshot_id = _identity(
                forecast_id, first.source, first.bookmaker, first.market, first.period,
                line_text or "", first.quote_phase, quoted.isoformat(),
            )
            odds = {row.selection: str(row.decimal_odds) for row in rows}
            existing = connection.execute(
                "SELECT odds_json,selections_json,retrieved_at_utc FROM forecast_quote_snapshots WHERE snapshot_id = ?",
                (snapshot_id,),
            ).fetchone()
            expected_values = (_json(sorted(expected)), _json(odds), retrieved.isoformat())
            if existing is not None:
                actual = (existing["selections_json"], existing["odds_json"], existing["retrieved_at_utc"])
                if actual != expected_values:
                    raise ValueError("quote snapshot identity collision with different immutable content")
            else:
                connection.execute("""
                    INSERT INTO forecast_quote_snapshots (
                        snapshot_id,forecast_id,source,bookmaker,market_id,period,line_text,
                        quote_phase,quoted_at_utc,retrieved_at_utc,selections_json,odds_json
                    ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
                """, (
                    snapshot_id, forecast_id, first.source, first.bookmaker, first.market,
                    first.period, line_text, first.quote_phase, quoted.isoformat(),
                    retrieved.isoformat(), expected_values[0], expected_values[1],
                ))
        return snapshot_id

    def list_quote_snapshots(self, forecast_id: str) -> tuple[dict[str, Any], ...]:
        """Return immutable bookmaker snapshots linked to one forecast."""
        with self._connect() as connection:
            if connection.execute(
                "SELECT 1 FROM forecast_records WHERE forecast_id = ?", (forecast_id,)
            ).fetchone() is None:
                raise KeyError(f"unknown forecast_id: {forecast_id}")
            rows = connection.execute(
                "SELECT * FROM forecast_quote_snapshots WHERE forecast_id = ? ORDER BY quoted_at_utc,snapshot_id",
                (forecast_id,),
            ).fetchall()
        return tuple({
            "snapshot_id": row["snapshot_id"], "source": row["source"],
            "bookmaker": row["bookmaker"], "market_id": row["market_id"],
            "period": row["period"], "line": row["line_text"],
            "quote_phase": row["quote_phase"], "quoted_at_utc": row["quoted_at_utc"],
            "retrieved_at_utc": row["retrieved_at_utc"],
            "selections": json.loads(row["selections_json"]),
            "decimal_odds": json.loads(row["odds_json"]),
        } for row in rows)

    def register_result_version(
        self, result: Any, *, revision: int, source_verified: bool, evidence_ref: str,
        correction_of: str | None = None,
    ) -> str:
        """Append a source-attributed score result version; verification is caller-asserted."""
        from omegaplus_engine.evaluation.score_settlement import MatchScoreResult

        if not isinstance(result, MatchScoreResult):
            raise TypeError("result must be a MatchScoreResult")
        if isinstance(revision, bool) or not isinstance(revision, int) or revision < 1:
            raise ValueError("revision must be a positive integer")
        if not isinstance(source_verified, bool) or source_verified is not True:
            raise ValueError("only caller-confirmed source-verified results may be registered")
        if not isinstance(evidence_ref, str) or not evidence_ref.strip():
            raise ValueError("evidence_ref must be a non-empty source reference")
        settled = _utc(result.settled_at_utc, "settled_at_utc")
        version_id = _identity(
            result.match_id, result.settlement_source, result.settlement_record_id, str(revision)
        )
        with self._connect() as connection:
            if correction_of is None:
                if revision != 1:
                    raise ValueError("initial result version must use revision=1")
            else:
                prior = connection.execute(
                    "SELECT fixture_id,settlement_source,settlement_record_id,revision FROM result_versions WHERE result_version_id = ?",
                    (correction_of,),
                ).fetchone()
                if prior is None:
                    raise KeyError(f"unknown correction_of result version: {correction_of}")
                if (prior["fixture_id"], prior["settlement_source"], prior["settlement_record_id"]) != (
                    result.match_id, result.settlement_source, result.settlement_record_id
                ):
                    raise ValueError("result correction must preserve fixture and source record identity")
                if revision != prior["revision"] + 1:
                    raise ValueError("result correction revision must increment by exactly one")
            row = (
                version_id, result.match_id, result.settlement_source, result.settlement_record_id,
                revision, correction_of, settled.isoformat(), result.full_time_home_goals,
                result.full_time_away_goals, result.first_half_home_goals,
                result.first_half_away_goals, 1, evidence_ref,
            )
            existing = connection.execute(
                "SELECT * FROM result_versions WHERE result_version_id = ?", (version_id,)
            ).fetchone()
            if existing is not None:
                fields = ("result_version_id","fixture_id","settlement_source","settlement_record_id",
                          "revision","correction_of","settled_at_utc","full_time_home_goals",
                          "full_time_away_goals","first_half_home_goals","first_half_away_goals",
                          "source_verified","evidence_ref")
                if tuple(existing[k] for k in fields) != row:
                    raise ValueError("result version identity collision with different immutable content")
            else:
                connection.execute("""
                    INSERT INTO result_versions (
                        result_version_id,fixture_id,settlement_source,settlement_record_id,
                        revision,correction_of,settled_at_utc,full_time_home_goals,
                        full_time_away_goals,first_half_home_goals,first_half_away_goals,
                        source_verified,evidence_ref
                    ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
                """, row)
        return version_id

    def register_signed_result_version(
        self, result: Any, *, revision: int, raw_payload: bytes, signature: str,
        provider_id: str, provider_secret: bytes, retrieved_at_utc: datetime,
        now_utc: datetime | None = None, max_age: timedelta | None = None,
        correction_of: str | None = None,
    ) -> str:
        """Verify provider-signed bytes inside the registry before appending a result.

        Unlike register_result_version(), this method does not trust a caller's
        source_verified boolean or evidence reference.
        """
        from omegaplus_engine.data.result_evidence import verify_signed_score_result

        if max_age is None:
            max_age = timedelta(hours=24)
        evidence = verify_signed_score_result(
            result=result,
            raw_payload=raw_payload,
            signature=signature,
            provider_id=provider_id,
            provider_record_id=getattr(result, "settlement_record_id", ""),
            provider_secret=provider_secret,
            retrieved_at_utc=retrieved_at_utc,
            now_utc=now_utc,
            max_age=max_age,
        )
        if provider_id != result.settlement_source:
            raise ValueError("provider_id must match result settlement_source")
        evidence_ref = (
            f"hmac-sha256:{evidence.provider_id}:{evidence.record_id}:"
            f"{evidence.payload_sha256}"
        )
        return self.register_result_version(
            result, revision=revision, source_verified=True,
            evidence_ref=evidence_ref, correction_of=correction_of,
        )

    def settle_forecast(
        self, forecast_id: str, result_version_id: str, quotes: Any, *,
        expected_selections: list[str] | tuple[str, ...],
    ) -> str:
        """Settle one forecast against an already-linked quote snapshot and result version."""
        from omegaplus_engine.data.market_odds import MarketQuote
        from omegaplus_engine.evaluation.score_settlement import (
            MatchScoreResult, settle_score_based_market,
        )

        rows = tuple(quotes)
        expected = tuple(expected_selections)
        if len(expected) < 2 or len(set(expected)) != len(expected):
            raise ValueError("expected_selections must contain at least two unique outcomes")
        if not rows or any(not isinstance(row, MarketQuote) for row in rows):
            raise ValueError("quotes must contain MarketQuote records")
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            forecast = connection.execute(
                "SELECT fixture_id,market_id,kickoff_utc,generated_at_utc,outcomes_json FROM forecast_records WHERE forecast_id = ?",
                (forecast_id,),
            ).fetchone()
            if forecast is None:
                raise KeyError(f"unknown forecast_id: {forecast_id}")
            result = connection.execute(
                "SELECT * FROM result_versions WHERE result_version_id = ?", (result_version_id,)
            ).fetchone()
            if result is None:
                raise KeyError(f"unknown result_version_id: {result_version_id}")
            if result["fixture_id"] != forecast["fixture_id"]:
                raise ValueError("result version fixture does not match forecast")
            if not result["source_verified"]:
                raise ValueError("result version is not source-verified")
            if datetime.fromisoformat(result["settled_at_utc"]) < datetime.fromisoformat(forecast["kickoff_utc"]):
                raise ValueError("result settlement timestamp precedes fixture kickoff")
            first = rows[0]
            if first.market != forecast["market_id"] or first.match_id != forecast["fixture_id"]:
                raise ValueError("quote fixture and market must match forecast")
            line_text = str(first.line) if first.line is not None else None
            snapshot_id = _identity(
                forecast_id, first.source, first.bookmaker, first.market, first.period,
                line_text or "", first.quote_phase, _utc(first.quoted_at_utc, "quoted_at_utc").isoformat(),
            )
            snapshot = connection.execute(
                "SELECT * FROM forecast_quote_snapshots WHERE snapshot_id = ? AND forecast_id = ?",
                (snapshot_id, forecast_id),
            ).fetchone()
            if snapshot is None:
                raise ValueError("settlement requires the exact quote snapshot previously linked to this forecast")
            if any(
                (q.match_id, q.source, q.bookmaker, q.market, q.period, q.line,
                 q.quote_phase, q.quoted_at_utc, q.retrieved_at_utc)
                != (first.match_id, first.source, first.bookmaker, first.market,
                    first.period, first.line, first.quote_phase,
                    first.quoted_at_utc, first.retrieved_at_utc)
                for q in rows
            ):
                raise ValueError("settlement quotes must share one exact retrieval snapshot")
            if _utc(first.retrieved_at_utc, "retrieved_at_utc").isoformat() != snapshot["retrieved_at_utc"]:
                raise ValueError("settlement retrieval timestamp differs from archived quote snapshot")
            supplied_odds = {q.selection: str(q.decimal_odds) for q in rows}
            supplied_selections = sorted(q.selection for q in rows)
            if supplied_odds != json.loads(snapshot["odds_json"]) or supplied_selections != json.loads(snapshot["selections_json"]):
                raise ValueError("settlement quotes differ from the archived forecast quote snapshot")
            if set(supplied_selections) != set(expected):
                raise ValueError("expected selections do not match the archived market outcome set")
            score = MatchScoreResult(
                match_id=result["fixture_id"],
                full_time_home_goals=result["full_time_home_goals"],
                full_time_away_goals=result["full_time_away_goals"],
                first_half_home_goals=result["first_half_home_goals"],
                first_half_away_goals=result["first_half_away_goals"],
                settled_at_utc=datetime.fromisoformat(result["settled_at_utc"]),
                settlement_source=result["settlement_source"],
                settlement_record_id=result["settlement_record_id"],
            )
            outcome = settle_score_based_market(rows, score)
            if outcome.winning_selection not in json.loads(forecast["outcomes_json"]):
                raise ValueError("settled winning selection is not in the forecast outcome contract")
            settlement_id = _identity(forecast_id, result_version_id, snapshot_id)
            prior_settlements = connection.execute(
                "SELECT COUNT(*) AS n FROM forecast_settlements WHERE forecast_id = ?",
                (forecast_id,),
            ).fetchone()["n"]
            if prior_settlements == 0:
                latest_event = connection.execute(
                    "SELECT event_type,occurred_at_utc FROM forecast_events WHERE forecast_id = ? ORDER BY occurred_at_utc DESC,event_id DESC LIMIT 1",
                    (forecast_id,),
                ).fetchone()
                if latest_event is not None:
                    if latest_event["event_type"] != "shadowed":
                        raise ValueError("forecast lifecycle is not eligible for first settlement")
                    if outcome.settled_at_utc <= datetime.fromisoformat(latest_event["occurred_at_utc"]):
                        raise ValueError("result settlement must follow the latest forecast lifecycle event")
            existing = connection.execute(
                "SELECT * FROM forecast_settlements WHERE settlement_id = ?", (settlement_id,)
            ).fetchone()
            if existing is not None:
                if existing["winning_selection"] != outcome.winning_selection:
                    raise ValueError("settlement identity collision with different outcome")
                return settlement_id
            connection.execute("""
                INSERT INTO forecast_settlements (
                    settlement_id,forecast_id,result_version_id,quote_snapshot_id,
                    winning_selection,settlement_type,settled_at_utc,created_at_utc
                ) VALUES (?,?,?,?,?,?,?,?)
            """, (
                settlement_id, forecast_id, result_version_id, snapshot_id,
                outcome.winning_selection, outcome.settlement_type,
                outcome.settled_at_utc.astimezone(timezone.utc).isoformat(),
                datetime.now(timezone.utc).isoformat(),
            ))
            if prior_settlements == 0:
                event_payload = {
                    "result_version_id": result_version_id,
                    "settlement_id": settlement_id,
                    "winning_selection": outcome.winning_selection,
                }
                event_id = _identity(
                    forecast_id, "settled", outcome.settled_at_utc.astimezone(timezone.utc).isoformat(),
                    _json(event_payload),
                )
                connection.execute(
                    "INSERT INTO forecast_events(event_id,forecast_id,event_type,occurred_at_utc,payload_json) VALUES(?,?,?,?,?)",
                    (event_id, forecast_id, "settled",
                     outcome.settled_at_utc.astimezone(timezone.utc).isoformat(), _json(event_payload)),
                )
        return settlement_id

    def list_result_versions(self, fixture_id: str) -> tuple[dict[str, Any], ...]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM result_versions WHERE fixture_id = ? ORDER BY revision,settled_at_utc",
                (fixture_id,),
            ).fetchall()
        return tuple(dict(row) for row in rows)

    def list_forecast_settlements(self, forecast_id: str) -> tuple[dict[str, Any], ...]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM forecast_settlements WHERE forecast_id = ? ORDER BY created_at_utc,settlement_id",
                (forecast_id,),
            ).fetchall()
        return tuple(dict(row) for row in rows)

    def append_event(
        self, forecast_id: str, event_type: str, *, occurred_at_utc: datetime,
        payload: Mapping[str, Any] | None = None, event_id: str | None = None,
    ) -> str:
        """Append a lifecycle event after validating the current derived state."""
        if event_type not in {"shadowed", "settled", "voided"}:
            raise ValueError("event_type must be shadowed, settled, or voided")
        occurred = _utc(occurred_at_utc, "occurred_at_utc")
        data = dict(payload or {})
        if event_type == "settled":
            raise ValueError(
                "settled events must be created through settle_forecast so quote and result evidence are linked"
            )
        if event_id is None:
            event_id = _identity(forecast_id, event_type, occurred.isoformat(), _json(data))
        with self._connect() as connection:
            record = connection.execute(
                "SELECT kickoff_utc FROM forecast_records WHERE forecast_id = ?", (forecast_id,)
            ).fetchone()
            if record is None:
                raise KeyError(f"unknown forecast_id: {forecast_id}")
            if occurred < datetime.fromisoformat(record["kickoff_utc"]):
                raise ValueError("lifecycle events cannot precede fixture kickoff")
            events = connection.execute(
                "SELECT event_type, occurred_at_utc FROM forecast_events WHERE forecast_id = ? ORDER BY occurred_at_utc,event_id",
                (forecast_id,),
            ).fetchall()
            state = events[-1]["event_type"] if events else "generated"
            if events and occurred <= datetime.fromisoformat(events[-1]["occurred_at_utc"]):
                raise ValueError("lifecycle event timestamps must increase strictly")
            allowed = {"generated": {"shadowed","settled","voided"}, "shadowed": {"settled","voided"}}
            if event_type not in allowed.get(state, set()):
                raise ValueError(f"invalid lifecycle transition: {state} -> {event_type}")
            connection.execute(
                "INSERT INTO forecast_events(event_id,forecast_id,event_type,occurred_at_utc,payload_json) VALUES(?,?,?,?,?)",
                (event_id, forecast_id, event_type, occurred.isoformat(), _json(data)),
            )
        return event_id

    def get_forecast(self, forecast_id: str) -> dict[str, Any]:
        with self._connect() as connection:
            row = connection.execute("SELECT * FROM forecast_records WHERE forecast_id = ?", (forecast_id,)).fetchone()
            if row is None:
                raise KeyError(f"unknown forecast_id: {forecast_id}")
            events = connection.execute(
                "SELECT event_id,event_type,occurred_at_utc,payload_json FROM forecast_events WHERE forecast_id = ? ORDER BY occurred_at_utc,event_id",
                (forecast_id,),
            ).fetchall()
        result = dict(row)
        for field in ("outcomes_json","raw_probabilities_json","probabilities_json","model_metadata_json"):
            result[field.removesuffix("_json")] = json.loads(result.pop(field))
        result["events"] = [
            {"event_id": e["event_id"], "event_type": e["event_type"],
             "occurred_at_utc": e["occurred_at_utc"], "payload": json.loads(e["payload_json"])}
            for e in events
        ]
        result["current_state"] = events[-1]["event_type"] if events else "generated"
        return result

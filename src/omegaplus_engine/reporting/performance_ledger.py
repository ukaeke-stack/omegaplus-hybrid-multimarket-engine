"""Append-only daily prediction publication and settlement ledger.

This ledger tracks user-facing selections independently of model research
validation. Pending selections are excluded from accuracy denominators; voids
are reported separately. Corrections are appended as explicit superseding
settlement events and never rewrite prior evidence.
"""
from __future__ import annotations

from contextlib import contextmanager
from datetime import date, datetime, timezone
from hashlib import sha256
import json
import math
from pathlib import Path
import sqlite3
import uuid
from zoneinfo import ZoneInfo


_WAT = ZoneInfo("Africa/Lagos")
_SCHEMA = """
CREATE TABLE IF NOT EXISTS published_reports (
    report_id TEXT PRIMARY KEY,
    report_date_wat TEXT NOT NULL,
    report_type TEXT NOT NULL,
    timezone_name TEXT NOT NULL,
    published_at_utc TEXT NOT NULL,
    source_manifest_json TEXT NOT NULL,
    report_fingerprint TEXT NOT NULL UNIQUE
);
CREATE TABLE IF NOT EXISTS published_selections (
    selection_id TEXT PRIMARY KEY,
    report_id TEXT NOT NULL REFERENCES published_reports(report_id),
    match_id TEXT NOT NULL,
    competition TEXT NOT NULL,
    home_team TEXT NOT NULL,
    away_team TEXT NOT NULL,
    kickoff_utc TEXT NOT NULL,
    kickoff_wat TEXT NOT NULL,
    market TEXT NOT NULL,
    selection TEXT NOT NULL,
    confidence_pct REAL NOT NULL CHECK(confidence_pct >= 0 AND confidence_pct <= 100),
    source_refs_json TEXT NOT NULL,
    selection_fingerprint TEXT NOT NULL UNIQUE,
    UNIQUE(report_id, match_id, market)
);
CREATE INDEX IF NOT EXISTS idx_selections_report
    ON published_selections(report_id, kickoff_utc);
CREATE TABLE IF NOT EXISTS settlement_events (
    event_id INTEGER PRIMARY KEY AUTOINCREMENT,
    selection_id TEXT NOT NULL REFERENCES published_selections(selection_id),
    status TEXT NOT NULL CHECK(status IN ('win', 'loss', 'void')),
    home_goals INTEGER,
    away_goals INTEGER,
    source_provenance TEXT NOT NULL,
    settled_at_utc TEXT NOT NULL,
    retrieved_at_utc TEXT NOT NULL,
    correction_of_event_id INTEGER REFERENCES settlement_events(event_id),
    event_fingerprint TEXT NOT NULL UNIQUE
);
CREATE INDEX IF NOT EXISTS idx_settlement_selection
    ON settlement_events(selection_id, event_id);
CREATE TRIGGER IF NOT EXISTS published_reports_no_update
BEFORE UPDATE ON published_reports
BEGIN SELECT RAISE(ABORT, 'published reports are append-only'); END;
CREATE TRIGGER IF NOT EXISTS published_reports_no_delete
BEFORE DELETE ON published_reports
BEGIN SELECT RAISE(ABORT, 'published reports are append-only'); END;
CREATE TRIGGER IF NOT EXISTS published_selections_no_update
BEFORE UPDATE ON published_selections
BEGIN SELECT RAISE(ABORT, 'published selections are append-only'); END;
CREATE TRIGGER IF NOT EXISTS published_selections_no_delete
BEFORE DELETE ON published_selections
BEGIN SELECT RAISE(ABORT, 'published selections are append-only'); END;
CREATE TRIGGER IF NOT EXISTS settlement_events_no_update
BEFORE UPDATE ON settlement_events
BEGIN SELECT RAISE(ABORT, 'settlement events are append-only'); END;
CREATE TRIGGER IF NOT EXISTS settlement_events_no_delete
BEFORE DELETE ON settlement_events
BEGIN SELECT RAISE(ABORT, 'settlement events are append-only'); END;
"""


def _utc(value: datetime, field: str) -> str:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    return value.astimezone(timezone.utc).isoformat()


def _canonical(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _fingerprint(value: object) -> str:
    return "sha256:" + sha256(_canonical(value).encode("utf-8")).hexdigest()


def _required_text(value: object, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be non-empty")
    return value.strip()


class PredictionPerformanceLedger:
    """Persist reports and selections, append verified settlements, derive stats."""

    def __init__(self, database: str | Path = ":memory:") -> None:
        self.database = str(database)
        self._memory_uri = None
        self._memory_anchor = None
        if self.database == ":memory:":
            self._memory_uri = f"file:omegaplus-performance-{uuid.uuid4().hex}?mode=memory&cache=shared"
            self._memory_anchor = sqlite3.connect(self._memory_uri, uri=True)
        with self._connection() as connection:
            connection.executescript(_SCHEMA)

    def _connect(self) -> sqlite3.Connection:
        if self._memory_uri is not None:
            connection = sqlite3.connect(self._memory_uri, uri=True)
        else:
            connection = sqlite3.connect(self.database)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        return connection

    @contextmanager
    def _connection(self):
        """Yield a transaction-capable connection and always release it."""
        connection = self._connect()
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def publish_report(
        self,
        *,
        report_id: str,
        report_date_wat: str,
        report_type: str,
        published_at_utc: datetime,
        selections: list[dict],
        source_manifest: dict | None = None,
    ) -> dict:
        report_id = _required_text(report_id, "report_id")
        report_type = _required_text(report_type, "report_type")
        try:
            report_date = date.fromisoformat(report_date_wat)
        except (TypeError, ValueError) as exc:
            raise ValueError("report_date_wat must be an ISO calendar date") from exc
        if not isinstance(selections, list) or not selections:
            raise ValueError("a published report must contain at least one selection")
        published = _utc(published_at_utc, "published_at_utc")
        if datetime.fromisoformat(published).astimezone(_WAT).date() != report_date:
            raise ValueError("published_at_utc must fall on report_date_wat in Africa/Lagos")
        manifest = source_manifest or {}
        if not isinstance(manifest, dict):
            raise ValueError("source_manifest must be a dictionary")

        normalized: list[dict] = []
        seen_ids: set[str] = set()
        for item in selections:
            if not isinstance(item, dict):
                raise ValueError("each selection must be a dictionary")
            selection_id = _required_text(item.get("selection_id"), "selection_id")
            if selection_id in seen_ids:
                raise ValueError("selection_id values must be unique within a report")
            seen_ids.add(selection_id)
            kickoff_value = item.get("kickoff_utc")
            if not isinstance(kickoff_value, datetime):
                raise ValueError("kickoff_utc must be a timezone-aware datetime")
            kickoff = _utc(kickoff_value, "kickoff_utc")
            confidence = item.get("confidence_pct")
            if isinstance(confidence, bool) or not isinstance(confidence, (int, float)) or not math.isfinite(confidence) or not 0 <= confidence <= 100:
                raise ValueError("confidence_pct must be finite and within [0, 100]")
            refs = item.get("source_refs", [])
            if not isinstance(refs, list) or any(not isinstance(ref, str) or not ref.strip() for ref in refs):
                raise ValueError("source_refs must be a list of non-empty strings")
            payload = {
                "selection_id": selection_id,
                "match_id": _required_text(item.get("match_id"), "match_id"),
                "competition": _required_text(item.get("competition"), "competition"),
                "home_team": _required_text(item.get("home_team"), "home_team"),
                "away_team": _required_text(item.get("away_team"), "away_team"),
                "kickoff_utc": kickoff,
                "market": _required_text(item.get("market"), "market"),
                "selection": _required_text(item.get("selection"), "selection"),
                "confidence_pct": float(confidence),
                "source_refs": sorted(set(ref.strip() for ref in refs)),
            }
            payload["kickoff_wat"] = datetime.fromisoformat(kickoff).astimezone(_WAT).isoformat()
            payload["selection_fingerprint"] = _fingerprint(payload)
            normalized.append(payload)

        report_payload = {
            "report_id": report_id,
            "report_date_wat": report_date.isoformat(),
            "report_type": report_type,
            "timezone_name": "Africa/Lagos",
            "published_at_utc": published,
            "source_manifest": manifest,
            "selections": normalized,
        }
        report_fp = _fingerprint(report_payload)
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                existing = connection.execute(
                    "SELECT report_fingerprint FROM published_reports WHERE report_id = ?",
                    (report_id,),
                ).fetchone()
                if existing:
                    if existing["report_fingerprint"] != report_fp:
                        raise ValueError("report_id already exists with different published content")
                    connection.execute("COMMIT")
                    return {"report_id": report_id, "status": "existing_report_reused", "report_fingerprint": report_fp}
                connection.execute(
                    """INSERT INTO published_reports VALUES (?, ?, ?, ?, ?, ?, ?)""",
                    (report_id, report_date.isoformat(), report_type, "Africa/Lagos",
                     published, _canonical(manifest), report_fp),
                )
                for item in normalized:
                    connection.execute(
                        """INSERT INTO published_selections VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                        (
                            item["selection_id"], report_id, item["match_id"], item["competition"],
                            item["home_team"], item["away_team"], item["kickoff_utc"], item["kickoff_wat"],
                            item["market"], item["selection"], item["confidence_pct"],
                            _canonical(item["source_refs"]), item["selection_fingerprint"],
                        ),
                    )
                connection.execute("COMMIT")
            except Exception:
                connection.execute("ROLLBACK")
                raise
        return {"report_id": report_id, "status": "report_published", "report_fingerprint": report_fp}

    def settle_over25_result(
        self,
        selection_id: str,
        *,
        result_state: str,
        home_goals: int,
        away_goals: int,
        source_provenance: str,
        settled_at_utc: datetime,
        retrieved_at_utc: datetime,
    ) -> dict:
        """Derive an Over 2.5 settlement from an explicitly final full-time score.

        This validates the result-state declaration and computes win/loss from
        the immutable published selection. It does not authenticate the source;
        callers must independently verify source identity and result evidence.
        """
        if result_state not in {"final", "finished", "full_time"}:
            raise ValueError("result_state must explicitly indicate a final result")
        for value, field in ((home_goals, "home_goals"), (away_goals, "away_goals")):
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError(f"{field} must be a non-negative integer")
        with self._connection() as connection:
            row = connection.execute(
                "SELECT market, selection FROM published_selections WHERE selection_id = ?",
                (selection_id,),
            ).fetchone()
        if row is None:
            raise KeyError("selection_id does not exist in the published ledger")
        if row["market"] != "over_2_5" or row["selection"].strip().lower() not in {
            "over 2.5", "over 2.5 goals"
        }:
            raise ValueError("selection is not a supported Over 2.5 goals prediction")
        status = "win" if home_goals + away_goals >= 3 else "loss"
        return self.append_settlement(
            selection_id,
            status=status,
            source_provenance=source_provenance,
            settled_at_utc=settled_at_utc,
            retrieved_at_utc=retrieved_at_utc,
            home_goals=home_goals,
            away_goals=away_goals,
        )

    def settle_over25_verified_consensus(
        self,
        selection_id: str,
        *,
        consensus: object,
        settled_at_utc: datetime,
    ) -> dict:
        """Settle an Over 2.5 tip from a reconciled multi-source FT consensus.

        The consensus object must come from the result-reconciliation layer.
        This method checks its structure and exact fixture identity against the
        published selection; it does not authenticate source adapters or prove
        that a caller-supplied consensus object is genuine.
        """
        match = getattr(consensus, "match_record", None)
        source_ids = getattr(consensus, "source_ids", None)
        fingerprint = getattr(consensus, "consensus_fingerprint", None)
        policy_version = getattr(consensus, "policy_version", None)
        if match is None or not isinstance(source_ids, tuple) or len(set(source_ids)) < 2:
            raise ValueError("consensus must contain a match record and at least two distinct sources")
        if any(not isinstance(source, str) or not source.strip() for source in source_ids):
            raise ValueError("consensus source identifiers must be non-empty strings")
        if not isinstance(fingerprint, str) or not fingerprint.startswith("sha256:"):
            raise ValueError("consensus fingerprint must be a SHA-256 fingerprint")
        if not isinstance(policy_version, str) or not policy_version.strip():
            raise ValueError("consensus policy version must be non-empty")

        required = ("match_id", "competition", "home_team", "away_team",
                    "kickoff_utc", "home_goals", "away_goals", "retrieved_at_utc")
        if any(not hasattr(match, field) for field in required):
            raise ValueError("consensus match record is incomplete")
        kickoff = _utc(match.kickoff_utc, "consensus kickoff_utc")
        retrieved = _utc(match.retrieved_at_utc, "consensus retrieved_at_utc")
        if datetime.fromisoformat(retrieved) < datetime.fromisoformat(kickoff):
            raise ValueError("consensus result retrieval cannot precede fixture kickoff")

        with self._connection() as connection:
            published = connection.execute(
                """SELECT match_id, competition, home_team, away_team, kickoff_utc
                   FROM published_selections WHERE selection_id = ?""",
                (selection_id,),
            ).fetchone()
        if published is None:
            raise KeyError("selection_id does not exist in the published ledger")
        actual_identity = (
            published["match_id"], published["competition"],
            published["home_team"], published["away_team"],
            datetime.fromisoformat(published["kickoff_utc"]).astimezone(timezone.utc),
        )
        consensus_identity = (
            match.match_id, match.competition, match.home_team, match.away_team,
            datetime.fromisoformat(kickoff).astimezone(timezone.utc),
        )
        if actual_identity != consensus_identity:
            raise ValueError("verified result consensus does not match the published fixture identity")

        provenance = _canonical({
            "kind": "reconciled_result_consensus",
            "source_ids": sorted(source_ids),
            "consensus_fingerprint": fingerprint,
            "policy_version": policy_version,
        })
        return self.settle_over25_result(
            selection_id,
            result_state="full_time",
            home_goals=match.home_goals,
            away_goals=match.away_goals,
            source_provenance=provenance,
            settled_at_utc=settled_at_utc,
            retrieved_at_utc=match.retrieved_at_utc,
        )

    def append_settlement(
        self,
        selection_id: str,
        *,
        status: str,
        source_provenance: str,
        settled_at_utc: datetime,
        retrieved_at_utc: datetime,
        home_goals: int | None = None,
        away_goals: int | None = None,
        correction_of_event_id: int | None = None,
    ) -> dict:
        selection_id = _required_text(selection_id, "selection_id")
        if status not in {"win", "loss", "void"}:
            raise ValueError("status must be win, loss, or void")
        source = _required_text(source_provenance, "source_provenance")
        settled = _utc(settled_at_utc, "settled_at_utc")
        retrieved = _utc(retrieved_at_utc, "retrieved_at_utc")
        if retrieved < settled:
            raise ValueError("retrieved_at_utc cannot precede settled_at_utc")
        if status == "void":
            if home_goals is not None or away_goals is not None:
                raise ValueError("void settlements must not include a score")
        else:
            for value, field in ((home_goals, "home_goals"), (away_goals, "away_goals")):
                if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                    raise ValueError(f"{field} must be a non-negative integer for win/loss")
        payload = {
            "selection_id": selection_id, "status": status, "home_goals": home_goals,
            "away_goals": away_goals, "source_provenance": source,
            "settled_at_utc": settled, "retrieved_at_utc": retrieved,
            "correction_of_event_id": correction_of_event_id,
        }
        fingerprint = _fingerprint(payload)
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                selection = connection.execute(
                    "SELECT kickoff_utc, market, selection FROM published_selections WHERE selection_id = ?",
                    (selection_id,),
                ).fetchone()
                if selection is None:
                    raise KeyError("selection_id does not exist in the published ledger")
                kickoff = datetime.fromisoformat(selection["kickoff_utc"])
                if datetime.fromisoformat(settled) < kickoff:
                    raise ValueError("settlement cannot precede fixture kickoff")
                if (
                    status != "void"
                    and selection["market"] == "over_2_5"
                    and selection["selection"].strip().lower() in {"over 2.5", "over 2.5 goals"}
                ):
                    expected_status = "win" if home_goals + away_goals >= 3 else "loss"
                    if status != expected_status:
                        raise ValueError(
                            "Over 2.5 settlement status must agree with the recorded full-time score"
                        )
                latest = connection.execute(
                    "SELECT event_id, event_fingerprint FROM settlement_events "
                    "WHERE selection_id = ? ORDER BY event_id DESC LIMIT 1",
                    (selection_id,),
                ).fetchone()
                if latest is not None:
                    if latest["event_fingerprint"] == fingerprint:
                        connection.execute("COMMIT")
                        return {"event_id": latest["event_id"], "status": "existing_settlement_reused"}
                    if correction_of_event_id != latest["event_id"]:
                        raise ValueError("a changed settlement must explicitly correct the latest event")
                elif correction_of_event_id is not None:
                    raise ValueError("cannot correct a settlement when no prior event exists")
                cursor = connection.execute(
                    """INSERT INTO settlement_events (
                        selection_id, status, home_goals, away_goals, source_provenance,
                        settled_at_utc, retrieved_at_utc, correction_of_event_id, event_fingerprint
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (selection_id, status, home_goals, away_goals, source, settled,
                     retrieved, correction_of_event_id, fingerprint),
                )
                connection.execute("COMMIT")
                return {"event_id": cursor.lastrowid, "status": "settlement_appended"}
            except Exception:
                connection.execute("ROLLBACK")
                raise

    def list_reports(self, *, limit: int = 20) -> list[dict]:
        """List actual immutable publications, newest first; never synthesize rows."""
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 100:
            raise ValueError("limit must be an integer from 1 to 100")
        with self._connection() as connection:
            rows = connection.execute(
                """
                SELECT r.report_id, r.report_date_wat, r.report_type,
                       r.timezone_name, r.published_at_utc, r.report_fingerprint,
                       COUNT(s.selection_id) AS selection_count
                FROM published_reports r
                LEFT JOIN published_selections s ON s.report_id = r.report_id
                GROUP BY r.report_id
                ORDER BY r.report_date_wat DESC, r.published_at_utc DESC, r.report_id DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        return [dict(row) for row in rows]

    def report_history(self, report_id: str) -> dict:
        """Return a report's original selections and complete settlement event history."""
        report_id = _required_text(report_id, "report_id")
        with self._connection() as connection:
            report = connection.execute(
                "SELECT * FROM published_reports WHERE report_id = ?", (report_id,)
            ).fetchone()
            if report is None:
                raise KeyError("report_id does not exist in the published ledger")
            selections = connection.execute(
                """SELECT * FROM published_selections
                   WHERE report_id = ? ORDER BY kickoff_utc, selection_id""",
                (report_id,),
            ).fetchall()
            result = []
            for selection in selections:
                events = connection.execute(
                    """SELECT event_id, status, home_goals, away_goals, source_provenance,
                              settled_at_utc, retrieved_at_utc, correction_of_event_id,
                              event_fingerprint
                       FROM settlement_events
                       WHERE selection_id = ? ORDER BY event_id""",
                    (selection["selection_id"],),
                ).fetchall()
                result.append({
                    "selection_id": selection["selection_id"],
                    "match_id": selection["match_id"],
                    "competition": selection["competition"],
                    "home_team": selection["home_team"],
                    "away_team": selection["away_team"],
                    "kickoff_utc": selection["kickoff_utc"],
                    "kickoff_wat": selection["kickoff_wat"],
                    "market": selection["market"],
                    "selection": selection["selection"],
                    "confidence_pct": selection["confidence_pct"],
                    "source_refs": json.loads(selection["source_refs_json"]),
                    "selection_fingerprint": selection["selection_fingerprint"],
                    "settlement_events": [dict(event) for event in events],
                })
        return {
            "report_id": report["report_id"],
            "report_date_wat": report["report_date_wat"],
            "report_type": report["report_type"],
            "timezone_name": report["timezone_name"],
            "published_at_utc": report["published_at_utc"],
            "source_manifest": json.loads(report["source_manifest_json"]),
            "report_fingerprint": report["report_fingerprint"],
            "selections": result,
        }

    def performance(self, *, report_date_wat: str | None = None, through_date_wat: str | None = None) -> dict:
        """Return daily or cumulative stats using only each selection's latest event."""
        if (report_date_wat is None) == (through_date_wat is None):
            raise ValueError("provide exactly one of report_date_wat or through_date_wat")
        target = report_date_wat if report_date_wat is not None else through_date_wat
        try:
            target_date = date.fromisoformat(target)
        except (TypeError, ValueError) as exc:
            raise ValueError("report date must be an ISO calendar date") from exc
        condition = "r.report_date_wat = ?" if report_date_wat is not None else "r.report_date_wat <= ?"
        with self._connection() as connection:
            rows = connection.execute(
                f"""
                SELECT s.selection_id, latest.status
                FROM published_selections s
                JOIN published_reports r ON r.report_id = s.report_id
                LEFT JOIN (
                    SELECT e.selection_id, e.status
                    FROM settlement_events e
                    JOIN (
                        SELECT selection_id, MAX(event_id) AS latest_id
                        FROM settlement_events GROUP BY selection_id
                    ) x ON x.latest_id = e.event_id
                ) latest ON latest.selection_id = s.selection_id
                WHERE {condition}
                """,
                (target_date.isoformat(),),
            ).fetchall()
        counts = {"published": len(rows), "win": 0, "loss": 0, "void": 0, "pending": 0}
        for row in rows:
            if row["status"] is None:
                counts["pending"] += 1
            else:
                counts[row["status"]] += 1
        decided = counts["win"] + counts["loss"]
        counts["settled_decisions"] = decided
        counts["accuracy_pct"] = (counts["win"] / decided * 100) if decided else None
        return counts

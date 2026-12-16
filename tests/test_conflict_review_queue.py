from datetime import datetime, timedelta, timezone
import sqlite3
import pytest

from omegaplus_engine.data.observation_reconciliation import ConflictValue, ObservationConflict
from omegaplus_engine.data.conflict_review_queue import ConflictReviewQueue

T0 = datetime(2026, 12, 16, 12, 0, tzinfo=timezone.utc)


def finding(home=2):
    return ObservationConflict(
        canonical_match_id="canonical-1",
        entity_type="result",
        field="home_goals",
        values=(
            ConflictValue("provider-a", "a-1", 1, home),
            ConflictValue("provider-b", "b-9", 8, 1),
        ),
    )


def test_record_is_idempotent_and_starts_pending_blocking(tmp_path):
    with ConflictReviewQueue(tmp_path / "review.sqlite") as queue:
        first = queue.record(finding(), detected_at_utc=T0)
        second = queue.record(finding(), detected_at_utc=T0 + timedelta(minutes=1))
        assert first["conflict_id"] == second["conflict_id"]
        assert first["status"] == "pending"
        assert first["blocking"] is True
        assert len(first["events"]) == 1


def test_review_requires_reviewer_evidence_and_rationale(tmp_path):
    with ConflictReviewQueue(tmp_path / "review.sqlite") as queue:
        item = queue.record(finding(), detected_at_utc=T0)
        with pytest.raises(ValueError, match="evidence_ref"):
            queue.review(item["conflict_id"], "resolved", reviewer="reviewer", evidence_ref=" ", rationale="checked", occurred_at_utc=T0)
        with pytest.raises(ValueError, match="reviewer"):
            queue.review(item["conflict_id"], "investigating", reviewer="", evidence_ref="ticket:1", rationale="checking", occurred_at_utc=T0)


def test_resolution_requires_evidence_and_stops_blocking(tmp_path):
    with ConflictReviewQueue(tmp_path / "review.sqlite") as queue:
        item = queue.record(finding(), detected_at_utc=T0)
        updated = queue.review(item["conflict_id"], "investigating", reviewer="analyst-1", evidence_ref="case:42", rationale="checking official notices", occurred_at_utc=T0 + timedelta(minutes=1))
        assert updated["blocking"] is True
        resolved = queue.review(item["conflict_id"], "resolved", reviewer="reviewer-2", evidence_ref="official-notice:abc", rationale="verified against competition notice", occurred_at_utc=T0 + timedelta(minutes=2))
        assert resolved["status"] == "resolved"
        assert resolved["blocking"] is False
        assert len(resolved["events"]) == 3


def test_escalated_conflict_remains_blocking_and_can_return_to_investigation(tmp_path):
    with ConflictReviewQueue(tmp_path / "review.sqlite") as queue:
        item = queue.record(finding(), detected_at_utc=T0)
        escalated = queue.review(item["conflict_id"], "escalated", reviewer="analyst", evidence_ref="case:9", rationale="sources materially disagree", occurred_at_utc=T0 + timedelta(minutes=1))
        assert escalated["blocking"] is True
        reopened = queue.review(item["conflict_id"], "investigating", reviewer="senior-reviewer", evidence_ref="case:9/update", rationale="additional evidence received", occurred_at_utc=T0 + timedelta(minutes=2))
        assert reopened["status"] == "investigating"
        assert reopened["blocking"] is True


def test_invalid_transition_and_resolved_terminal_state_are_rejected(tmp_path):
    with ConflictReviewQueue(tmp_path / "review.sqlite") as queue:
        item = queue.record(finding(), detected_at_utc=T0)
        with pytest.raises(ValueError, match="invalid conflict review transition"):
            queue.review(item["conflict_id"], "resolved", reviewer="r", evidence_ref="e", rationale="x", occurred_at_utc=T0)
        queue.review(item["conflict_id"], "investigating", reviewer="r", evidence_ref="e", rationale="x", occurred_at_utc=T0)
        queue.review(item["conflict_id"], "resolved", reviewer="r", evidence_ref="official:e", rationale="confirmed", occurred_at_utc=T0)
        with pytest.raises(ValueError, match="invalid conflict review transition"):
            queue.review(item["conflict_id"], "investigating", reviewer="r", evidence_ref="e", rationale="reopen not allowed", occurred_at_utc=T0)


def test_conflict_snapshot_and_events_are_append_only(tmp_path):
    with ConflictReviewQueue(tmp_path / "review.sqlite") as queue:
        item = queue.record(finding(), detected_at_utc=T0)
        with pytest.raises(sqlite3.IntegrityError, match="immutable"):
            queue._db.execute("UPDATE conflict_items SET snapshot_json='{}'")
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            queue._db.execute("DELETE FROM conflict_review_events")
        assert queue.get(item["conflict_id"])["snapshot"]["field"] == "home_goals"


def test_blocking_only_list_excludes_only_resolved(tmp_path):
    with ConflictReviewQueue(tmp_path / "review.sqlite") as queue:
        pending = queue.record(finding(), detected_at_utc=T0)
        other = queue.record(finding(home=3), detected_at_utc=T0)
        queue.review(other["conflict_id"], "investigating", reviewer="r", evidence_ref="case:2", rationale="review", occurred_at_utc=T0)
        assert {x["conflict_id"] for x in queue.list_conflicts(blocking_only=True)} == {pending["conflict_id"], other["conflict_id"]}


def test_rejects_naive_timestamps_and_insufficient_values(tmp_path):
    with ConflictReviewQueue(tmp_path / "review.sqlite") as queue:
        with pytest.raises(ValueError, match="timezone-aware"):
            queue.record(finding(), detected_at_utc=datetime(2026, 12, 16))
        bad = ObservationConflict("c", "fixture", "status", (ConflictValue("a", "1", 1, "x"),))
        with pytest.raises(ValueError, match="at least two"):
            queue.record(bad, detected_at_utc=T0)

from datetime import date, datetime, timezone

import pytest

from omegaplus_engine.data.schema_v2 import CanonicalMatchV2
from omegaplus_engine.data.v2_training_eligibility import (
    audit_v2_training_eligibility,
)


def _record(match_id, *, precision="timestamp", licence="CC0", kickoff=None):
    kickoff = kickoff or (
        datetime(2024, 8, 1, 15, 0, tzinfo=timezone.utc)
        if precision == "timestamp" else None
    )
    return CanonicalMatchV2(
        match_id=match_id, competition_id="eng1",
        competition_name="Example League", country="England", season="2024-25",
        round=None, match_date=(kickoff.astimezone(timezone.utc).date() if kickoff else date(2024, 8, 1)), kickoff_utc=kickoff,
        date_precision=precision, home_team="Home FC", away_team="Away FC",
        home_goals=2, away_goals=1, source="wfd",
        retrieved_at_utc=datetime(2026, 12, 13, tzinfo=timezone.utc),
        upstream_source="Open source", upstream_source_url="https://example.org/match",
        upstream_licence=licence,
    )


def test_audit_only_admits_timestamped_rows_with_explicitly_allowlisted_licence():
    rows = [
        _record("date-only", precision="date"),
        _record("unapproved", licence="Unknown licence"),
        _record("eligible-later", kickoff=datetime(2024, 8, 2, 15, tzinfo=timezone.utc)),
        _record("eligible-earlier"),
    ]
    audit = audit_v2_training_eligibility(
        rows, training_licence_allowlist=[" cc0 "]
    )
    assert [row.match_id for row in audit.eligible_records] == [
        "eligible-earlier", "eligible-later"
    ]
    assert audit.input_count == 4
    assert audit.eligible_count == 2
    assert audit.excluded_count == 2
    assert audit.date_only_count == 1
    assert audit.unapproved_licence_count == 1
    assert audit.to_dict()["counts_by_licence"] == {
        "CC0": 3, "Unknown licence": 1
    }
    reasons = {item.match_id: item.reasons for item in audit.excluded_records}
    assert reasons["date-only"] == ("date_only_no_verified_kickoff",)
    assert reasons["unapproved"] == ("upstream_licence_not_allowlisted",)


def test_record_can_have_multiple_exclusion_reasons():
    audit = audit_v2_training_eligibility(
        [_record("excluded", precision="date", licence="Unknown")],
        training_licence_allowlist=["CC0"],
    )
    assert audit.excluded_records[0].reasons == (
        "date_only_no_verified_kickoff", "upstream_licence_not_allowlisted"
    )


def test_empty_allowlist_fails_closed():
    with pytest.raises(ValueError, match="non-empty"):
        audit_v2_training_eligibility([_record("one")], training_licence_allowlist=[])


def test_blank_allowlist_entry_is_rejected():
    with pytest.raises(ValueError, match="non-empty strings"):
        audit_v2_training_eligibility([_record("one")], training_licence_allowlist=[" "])


def test_duplicate_match_ids_are_rejected():
    row = _record("duplicate")
    with pytest.raises(ValueError, match="duplicate match_id"):
        audit_v2_training_eligibility(
            [row, row], training_licence_allowlist=["CC0"]
        )


def test_audit_reports_competition_counts_without_claiming_coverage():
    rows = [_record("one"), _record("two")]
    audit = audit_v2_training_eligibility(rows, training_licence_allowlist=["CC0"])
    assert audit.counts_by_competition == {"eng1": 2}

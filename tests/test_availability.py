from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.data.availability import (
    ResultAvailability, audit_availability_coverage, read_availability_ledger,
    validate_availability_ledger, version_visible_at, write_availability_ledger,
)

BASE = datetime(2026, 1, 1, tzinfo=timezone.utc)


def version(mid, vid, available_day, retrieved_day, evidence=None, method="provider_timestamp"):
    return ResultAvailability(
        match_id=mid, version_id=vid,
        result_available_at_utc=BASE + timedelta(days=available_day),
        retrieved_at_utc=BASE + timedelta(days=retrieved_day),
        availability_method=method,
        evidence_ref=evidence or f"archive:{mid}:{vid}",
        provider="provider-a",
    )


def test_bulk_retrieval_time_is_not_used_as_result_availability():
    row = version("m1", "v1", 1, 30)
    assert row.result_available_at_utc == BASE + timedelta(days=1)
    assert row.retrieved_at_utc == BASE + timedelta(days=30)
    assert version_visible_at([row], match_id="m1", cutoff_utc=BASE + timedelta(days=2)) == row


def test_later_correction_does_not_leak_backwards():
    original = version("m1", "v1", 1, 2)
    correction = version("m1", "v2", 10, 11)
    assert version_visible_at(
        [original, correction], match_id="m1", cutoff_utc=BASE + timedelta(days=5)
    ) == original
    assert version_visible_at(
        [original, correction], match_id="m1", cutoff_utc=BASE + timedelta(days=12)
    ) == correction


def test_unknown_or_future_availability_is_not_visible():
    row = version("m1", "v1", 3, 4)
    assert version_visible_at(
        [row], match_id="m1", cutoff_utc=BASE + timedelta(days=2)
    ) is None


def test_duplicate_versions_and_same_time_ambiguity_fail_closed():
    row = version("m1", "v1", 1, 2)
    with pytest.raises(ValueError, match="duplicate"):
        validate_availability_ledger([row, row])
    other = version("m1", "v2", 1, 3)
    with pytest.raises(ValueError, match="ambiguous"):
        version_visible_at([row, other], match_id="m1", cutoff_utc=BASE + timedelta(days=2))


def test_invalid_timestamps_and_methods_are_rejected():
    with pytest.raises(ValueError, match="timezone-aware"):
        version("m1", "v1", 1, 2).__class__(
            match_id="m1", version_id="v1",
            result_available_at_utc=datetime(2026, 1, 2),
            retrieved_at_utc=BASE + timedelta(days=3),
            availability_method="provider_timestamp",
            evidence_ref="archive:1", provider="provider-a",
        )
    with pytest.raises(ValueError, match="later than retrieved"):
        version("m1", "v1", 5, 2)
    with pytest.raises(ValueError, match="availability_method"):
        version("m1", "v1", 1, 2, method="guessed")


def test_coverage_reports_missing_rows_without_inference():
    rows = [version("m1", "v1", 1, 2), version("m2", "v1", 1, 2)]
    report = audit_availability_coverage(["m1", "m2", "m3"], rows)
    assert report.fixture_count == 3
    assert report.covered_fixture_count == 2
    assert report.missing_fixture_count == 1
    assert report.orphan_fixture_count == 0
    assert report.coverage_rate == pytest.approx(2 / 3)


def test_ledger_csv_round_trip_preserves_provenance(tmp_path):
    rows = [version("m1", "v1", 1, 2), version("m1", "v2", 3, 4, method="archived_observation")]
    path = write_availability_ledger(rows, tmp_path / "availability.csv")
    loaded = read_availability_ledger(path)
    assert loaded == validate_availability_ledger(rows)


def test_csv_reader_rejects_wrong_schema(tmp_path):
    path = tmp_path / "bad.csv"
    path.write_text("match_id,retrieved_at_utc\nm1,2026-01-01T00:00:00Z\n")
    with pytest.raises(ValueError, match="schema"):
        read_availability_ledger(path)

def test_finalization_time_is_validated_but_not_assumed_to_equal_availability():
    row = ResultAvailability(
        match_id="m-final", version_id="v1",
        result_available_at_utc=BASE + timedelta(days=2),
        retrieved_at_utc=BASE + timedelta(days=4),
        result_finalized_at_utc=BASE + timedelta(days=3),
        availability_method="provider_timestamp",
        evidence_ref="provider:record:final", provider="provider-a",
    )
    assert row.result_finalized_at_utc > row.result_available_at_utc


def test_coverage_separates_orphan_fixture_ids_from_valid_coverage():
    rows = [
        version("m1", "v1", 1, 2),
        version("unknown-match", "v1", 1, 2, method="archived_observation"),
    ]
    report = audit_availability_coverage(["m1", "m2"], rows)
    assert report.fixture_count == 2
    assert report.covered_fixture_count == 1
    assert report.missing_fixture_count == 1
    assert report.orphan_fixture_count == 1
    assert report.method_counts == {"provider_timestamp": 1}

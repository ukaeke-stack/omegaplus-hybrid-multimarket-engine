from omegaplus_engine.data.result_poll_ordering import (
    TimedResultObservation,
    derive_ordered_availability,
)


def obs(state, wall, mono, domain="boot-a"):
    return TimedResultObservation(state, wall, domain, mono)


def test_orders_same_clock_domain_by_monotonic_not_wall_clock():
    result = derive_ordered_availability([
        obs("completed", "2026-12-20T07:59:50+00:00", 20.0),
        obs("not_settled", "2026-12-20T08:00:00+00:00", 10.0),
    ])
    assert result.status == "bracketed"
    assert result.last_not_settled_at_utc == "2026-12-20T08:00:00+00:00"
    assert result.first_completed_at_utc == "2026-12-20T07:59:50+00:00"
    assert result.interval_seconds is None


def test_wall_clock_duration_is_available_when_wall_clock_is_consistent():
    result = derive_ordered_availability([
        obs("not_settled", "2026-12-20T08:00:00+00:00", 10.0),
        obs("completed", "2026-12-20T08:05:00+00:00", 20.0),
    ])
    assert result.status == "bracketed"
    assert result.interval_seconds == 300


def test_cross_boot_observations_are_ambiguous():
    result = derive_ordered_availability([
        obs("not_settled", "2026-12-20T08:00:00+00:00", 10.0, "boot-a"),
        obs("completed", "2026-12-20T08:05:00+00:00", 20.0, "boot-b"),
    ])
    assert result.status == "ambiguous"
    assert result.reason == "observations_span_clock_domains"


def test_missing_monotonic_sample_fails_closed():
    result = derive_ordered_availability([
        obs("not_settled", "2026-12-20T08:00:00+00:00", None),
        obs("completed", "2026-12-20T08:05:00+00:00", 20.0),
    ])
    assert result.status == "ambiguous"
    assert result.reason == "missing_or_invalid_monotonic_sample"


def test_duplicate_monotonic_samples_are_ambiguous():
    result = derive_ordered_availability([
        obs("not_settled", "2026-12-20T08:00:00+00:00", 10.0),
        obs("completed", "2026-12-20T08:05:00+00:00", 10.0),
    ])
    assert result.status == "ambiguous"
    assert result.reason == "non_unique_monotonic_samples"


def test_failed_and_unknown_attempts_do_not_form_result_bracket():
    result = derive_ordered_availability([
        obs("poll_error", None, None),
        obs("unknown", "2026-12-20T08:01:00+00:00", 11.0),
    ])
    assert result.status == "insufficient_evidence"

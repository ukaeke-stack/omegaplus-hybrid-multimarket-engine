from types import SimpleNamespace

import pytest

from omegaplus_engine.data.clock_domain import linux_monotonic_clock_domain_id


BOOT_A = "9a7d8b2e-8c9f-4e41-9b5f-8b7c6d5e4f30"
BOOT_B = "4b8f6c2d-1e3a-4f5b-9c7d-2a1b0e8f6d43"


def info(implementation="clock_gettime(CLOCK_MONOTONIC)", resolution=1e-9, adjustable=False):
    return SimpleNamespace(
        implementation=implementation,
        resolution=resolution,
        adjustable=adjustable,
    )


def test_domain_id_is_stable_across_process_restarts_within_same_boot(tmp_path):
    boot_file = tmp_path / "boot_id"
    boot_file.write_text(BOOT_A, encoding="ascii")

    first_process = linux_monotonic_clock_domain_id(
        boot_id_path=boot_file, clock_info=lambda name: info()
    )
    restarted_process = linux_monotonic_clock_domain_id(
        boot_id_path=boot_file, clock_info=lambda name: info()
    )

    assert first_process == restarted_process
    assert "pid" not in first_process.lower()


def test_domain_id_changes_after_host_reboot(tmp_path):
    boot_file = tmp_path / "boot_id"
    boot_file.write_text(BOOT_A, encoding="ascii")
    before_reboot = linux_monotonic_clock_domain_id(
        boot_id_path=boot_file, clock_info=lambda name: info()
    )

    boot_file.write_text(BOOT_B, encoding="ascii")
    after_reboot = linux_monotonic_clock_domain_id(
        boot_id_path=boot_file, clock_info=lambda name: info()
    )

    assert before_reboot != after_reboot


def test_domain_id_changes_when_monotonic_implementation_changes(tmp_path):
    boot_file = tmp_path / "boot_id"
    boot_file.write_text(BOOT_A, encoding="ascii")
    first = linux_monotonic_clock_domain_id(
        boot_id_path=boot_file, clock_info=lambda name: info("clock_gettime(A)")
    )
    second = linux_monotonic_clock_domain_id(
        boot_id_path=boot_file, clock_info=lambda name: info("clock_gettime(B)")
    )
    assert first != second


@pytest.mark.parametrize("boot_value", ["", "not-a-uuid", "1234"])
def test_missing_or_invalid_boot_id_fails_closed(tmp_path, boot_value):
    boot_file = tmp_path / "boot_id"
    boot_file.write_text(boot_value, encoding="ascii")
    with pytest.raises(RuntimeError, match="valid Linux kernel boot ID"):
        linux_monotonic_clock_domain_id(
            boot_id_path=boot_file, clock_info=lambda name: info()
        )


def test_unreadable_boot_id_fails_closed(tmp_path):
    with pytest.raises(RuntimeError, match="valid Linux kernel boot ID"):
        linux_monotonic_clock_domain_id(
            boot_id_path=tmp_path / "missing",
            clock_info=lambda name: info(),
        )


def test_non_linux_platform_fails_closed(tmp_path):
    boot_file = tmp_path / "boot_id"
    boot_file.write_text(BOOT_A, encoding="ascii")
    with pytest.raises(RuntimeError, match="unavailable"):
        linux_monotonic_clock_domain_id(
            boot_id_path=boot_file, clock_info=lambda name: info(), platform="darwin"
        )


@pytest.mark.parametrize(
    "clock_metadata",
    [
        info(implementation=""),
        info(resolution=0),
        info(resolution=float("nan")),
        info(resolution=float("inf")),
        info(adjustable=1),
    ],
)
def test_invalid_clock_metadata_fails_closed(tmp_path, clock_metadata):
    boot_file = tmp_path / "boot_id"
    boot_file.write_text(BOOT_A, encoding="ascii")
    with pytest.raises(RuntimeError):
        linux_monotonic_clock_domain_id(
            boot_id_path=boot_file, clock_info=lambda name: clock_metadata
        )


def test_clock_domain_adapter_can_be_injected_into_result_poll_wrapper(tmp_path):
    from datetime import datetime, timedelta, timezone

    from omegaplus_engine.data.result_poll_ledger import (
        ResultPollLedger,
        ResultPollResponse,
        execute_result_poll,
    )

    boot_file = tmp_path / "boot_id"
    boot_file.write_text(BOOT_A, encoding="ascii")
    domain_id = linux_monotonic_clock_domain_id(
        boot_id_path=boot_file, clock_info=lambda name: info()
    )
    base = datetime(2026, 12, 21, 8, 0, tzinfo=timezone.utc)
    times = iter([base, base + timedelta(seconds=2), base + timedelta(seconds=3)])
    monotonic = iter([100.0, 102.0])
    ledger = ResultPollLedger(tmp_path / "polls.sqlite")

    execute_result_poll(
        ledger,
        provider_id="offline-test-provider",
        provider_fixture_id="fixture-boot-domain",
        canonical_fixture_id=None,
        source_endpoint="https://example.test/results",
        transport=lambda: ResultPollResponse(200, b'{"status":"completed"}', "completed"),
        clock=lambda: next(times),
        monotonic_clock=lambda: next(monotonic),
        clock_domain_id=domain_id,
        provenance={"test": "offline"},
    )

    row = ledger.attempts("offline-test-provider", "fixture-boot-domain")[0]
    assert row["clock_domain_id"] == domain_id
    assert row["monotonic_received"] == 102.0
    assert row["transport_elapsed_seconds"] == 2.0


def test_linux_poll_entrypoint_resolves_identity_before_transport(tmp_path, monkeypatch):
    from datetime import datetime, timedelta, timezone

    from omegaplus_engine.data import clock_domain
    from omegaplus_engine.data.result_poll_ledger import (
        ResultPollLedger,
        ResultPollResponse,
        execute_linux_result_poll,
    )

    domain_id = "linux:test-boot:monotonic:test-clock"
    monkeypatch.setattr(clock_domain, "linux_monotonic_clock_domain_id", lambda: domain_id)
    base = datetime(2026, 12, 21, 8, 0, tzinfo=timezone.utc)
    times = iter([base, base + timedelta(seconds=1), base + timedelta(seconds=2)])
    monotonic = iter([10.0, 11.0])
    ledger = ResultPollLedger(tmp_path / "linux-entry.sqlite")
    transport_called = []

    execute_linux_result_poll(
        ledger,
        provider_id="offline-test-provider",
        provider_fixture_id="linux-entry-fixture",
        canonical_fixture_id=None,
        source_endpoint="https://example.test/results",
        transport=lambda: (
            transport_called.append(True)
            or ResultPollResponse(200, b'{"status":"completed"}', "completed")
        ),
        clock=lambda: next(times),
        monotonic_clock=lambda: next(monotonic),
        provenance={"test": "offline"},
    )

    row = ledger.attempts("offline-test-provider", "linux-entry-fixture")[0]
    assert transport_called == [True]
    assert row["clock_domain_id"] == domain_id
    assert row["monotonic_received"] == 11.0


def test_linux_poll_entrypoint_does_not_call_transport_without_identity(tmp_path, monkeypatch):
    from omegaplus_engine.data import clock_domain
    from omegaplus_engine.data.result_poll_ledger import (
        ResultPollLedger,
        execute_linux_result_poll,
    )

    def unavailable():
        raise RuntimeError("boot identity unavailable")

    monkeypatch.setattr(clock_domain, "linux_monotonic_clock_domain_id", unavailable)
    called = []
    ledger = ResultPollLedger(tmp_path / "identity-fail.sqlite")

    with pytest.raises(RuntimeError, match="boot identity unavailable"):
        execute_linux_result_poll(
            ledger,
            provider_id="offline-test-provider",
            provider_fixture_id="identity-fail-fixture",
            canonical_fixture_id=None,
            source_endpoint="https://example.test/results",
            transport=lambda: called.append(True),
            clock=lambda: None,
            provenance={"test": "offline"},
        )

    assert called == []
    assert ledger.attempts("offline-test-provider", "identity-fail-fixture") == ()

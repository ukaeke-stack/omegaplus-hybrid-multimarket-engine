from datetime import datetime, timezone

import pytest

from omegaplus_engine.data.adapters import AvailabilityCsvAdapter
from omegaplus_engine.data.availability import (
    ResultAvailability,
    write_availability_ledger,
)


UTC = timezone.utc


def row(provider="archive-demo", evidence_ref="https://archive.example/m1/v1"):
    return ResultAvailability(
        match_id="m1",
        version_id="v1",
        result_available_at_utc=datetime(2025, 8, 1, 17, tzinfo=UTC),
        retrieved_at_utc=datetime(2025, 8, 2, 9, tzinfo=UTC),
        availability_method="archived_observation",
        evidence_ref=evidence_ref,
        provider=provider,
    )


def test_availability_adapter_loads_valid_source_attributed_evidence(tmp_path):
    path = tmp_path / "availability.csv"
    write_availability_ledger([row()], path)

    records = AvailabilityCsvAdapter("archive-demo", path).fetch_availability()

    assert len(records) == 1
    assert records[0].match_id == "m1"
    assert records[0].result_available_at_utc == datetime(2025, 8, 1, 17, tzinfo=UTC)


def test_availability_adapter_rejects_provider_mismatch(tmp_path):
    path = tmp_path / "availability.csv"
    write_availability_ledger([row(provider="unregistered-provider")], path)

    with pytest.raises(ValueError, match="provider must match"):
        AvailabilityCsvAdapter("archive-demo", path).fetch_availability()


def test_availability_adapter_rejects_non_https_evidence_reference(tmp_path):
    path = tmp_path / "availability.csv"
    write_availability_ledger([row(evidence_ref="file:///tmp/archive.html")], path)

    with pytest.raises(ValueError, match="absolute HTTPS URL"):
        AvailabilityCsvAdapter("archive-demo", path).fetch_availability()


def test_availability_adapter_rejects_missing_file(tmp_path):
    with pytest.raises(FileNotFoundError):
        AvailabilityCsvAdapter("archive-demo", tmp_path / "missing.csv").fetch_availability()


def test_availability_adapter_rejects_empty_ledger(tmp_path):
    path = tmp_path / "availability.csv"
    path.write_text(
        "match_id,version_id,result_available_at_utc,retrieved_at_utc,"
        "result_finalized_at_utc,availability_method,evidence_ref,provider\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="contains no evidence records"):
        AvailabilityCsvAdapter("archive-demo", path).fetch_availability()

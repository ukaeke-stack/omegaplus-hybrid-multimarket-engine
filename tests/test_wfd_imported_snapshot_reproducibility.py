"""Optional round-trip checks for the actual imported WFD v2 snapshots.

Set OMEGAPLUS_WFD_CANONICAL_V2 and/or OMEGAPLUS_WFD_RESEARCH_V2 to the
corresponding imported CSV path to enable these integration checks. The normal
unit suite does not require shipping the licensed dataset in the repository.
"""
import os
from pathlib import Path

import pytest

from omegaplus_engine.data.schema_v2 import (
    canonical_v2_sha256,
    read_v2_snapshot,
    write_v2_snapshot,
)


@pytest.mark.parametrize(
    "environment_variable",
    ["OMEGAPLUS_WFD_CANONICAL_V2", "OMEGAPLUS_WFD_RESEARCH_V2"],
)
def test_actual_imported_wfd_snapshot_export_reload_is_reproducible(
    environment_variable, tmp_path
):
    configured_path = os.environ.get(environment_variable)
    if not configured_path:
        pytest.skip(f"{environment_variable} is not configured")
    source = Path(configured_path)
    assert source.is_file(), f"configured WFD snapshot does not exist: {source}"

    imported = read_v2_snapshot(source)
    assert len(imported) == 114_465
    assert all(row.date_precision == "date" for row in imported)
    assert all(row.kickoff_utc is None for row in imported)
    imported_digest = canonical_v2_sha256(imported)
    precision_counts = {
        precision: sum(row.date_precision == precision for row in imported)
        for precision in ("date", "timestamp")
    }

    exported_path = write_v2_snapshot(imported, tmp_path / source.name)
    reloaded = read_v2_snapshot(exported_path)

    assert reloaded == sorted(imported, key=lambda row: row.match_id)
    assert canonical_v2_sha256(reloaded) == imported_digest
    assert len(reloaded) == len(imported)
    assert all(row.date_precision == "date" for row in reloaded)
    assert {
        precision: sum(row.date_precision == precision for row in reloaded)
        for precision in ("date", "timestamp")
    } == precision_counts
    assert all(row.kickoff_utc is None for row in reloaded if row.date_precision == "date")

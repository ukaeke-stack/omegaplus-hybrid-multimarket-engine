from copy import deepcopy
import pytest

from omegaplus_engine.learning.dataset_provenance import (
    build_dataset_manifest,
    verify_dataset_manifest,
)


META = {
    "dataset_id": "season-2025",
    "dataset_role": "train",
    "source_name": "licensed-results-provider",
    "source_reference": "provider-export-2025",
    "access_basis": "contract-reference-123",
    "label_schema": "full_time_goals_v1",
    "window_start_utc": "2025-01-01T00:00:00Z",
    "window_end_utc": "2026-01-01T00:00:00Z",
    "settlement_cutoff_utc": "2026-01-02T00:00:00Z",
    "created_at_utc": "2026-01-03T00:00:00Z",
}
ROWS = [
    {
        "fixture_id": "fixture-b",
        "kickoff_at_utc": "2025-05-02T15:00:00Z",
        "settled_at_utc": "2025-05-02T17:00:00Z",
        "target": 3,
        "source_reference": "provider-match-b",
    },
    {
        "fixture_id": "fixture-a",
        "kickoff_at_utc": "2025-04-01T12:00:00+00:00",
        "settled_at_utc": "2025-04-01T14:00:00Z",
        "target": 1,
        "source_reference": "provider-match-a",
    },
]


def test_manifest_is_deterministic_and_order_independent():
    first = build_dataset_manifest(META, ROWS)
    second = build_dataset_manifest(META, list(reversed(ROWS)))
    assert first == second
    assert [row["fixture_id"] for row in first["rows"]] == ["fixture-a", "fixture-b"]
    assert verify_dataset_manifest(first)


def test_manifest_binds_rows_and_metadata():
    original = build_dataset_manifest(META, ROWS)
    changed_rows = deepcopy(ROWS)
    changed_rows[0]["target"] = 4
    changed = build_dataset_manifest(META, changed_rows)
    assert original["manifest_fingerprint"] != changed["manifest_fingerprint"]


def test_rejects_duplicate_fixture_ids():
    with pytest.raises(ValueError, match="duplicate fixture_id"):
        build_dataset_manifest(META, ROWS + [dict(ROWS[0])])


@pytest.mark.parametrize("field,value", [
    ("window_start_utc", "2025-01-01T00:00:00"),
    ("window_end_utc", "2024-01-01T00:00:00Z"),
    ("settlement_cutoff_utc", "2025-12-31T00:00:00Z"),
    ("created_at_utc", "2026-01-01T00:00:00Z"),
])
def test_rejects_invalid_dataset_time_boundaries(field, value):
    metadata = dict(META)
    metadata[field] = value
    with pytest.raises(ValueError):
        build_dataset_manifest(metadata, ROWS)


def test_rejects_kickoff_outside_declared_window():
    rows = deepcopy(ROWS)
    rows[0]["kickoff_at_utc"] = "2026-01-01T00:00:00Z"
    with pytest.raises(ValueError, match="outside dataset window"):
        build_dataset_manifest(META, rows)


def test_rejects_unsettled_or_future_label():
    rows = deepcopy(ROWS)
    rows[0]["settled_at_utc"] = "2026-01-03T00:00:00Z"
    with pytest.raises(ValueError, match="after settlement cutoff"):
        build_dataset_manifest(META, rows)


def test_rejects_settlement_before_kickoff():
    rows = deepcopy(ROWS)
    rows[0]["settled_at_utc"] = "2025-05-02T14:00:00Z"
    with pytest.raises(ValueError, match="settled before kickoff"):
        build_dataset_manifest(META, rows)


def test_rejects_missing_or_extra_fields():
    with pytest.raises(ValueError, match="exact manifest schema"):
        build_dataset_manifest({**META, "unreviewed": True}, ROWS)
    with pytest.raises(ValueError, match="exact row schema"):
        build_dataset_manifest(META, [{**ROWS[0], "unreviewed": True}])


def test_rejects_invalid_role_and_empty_dataset():
    with pytest.raises(ValueError, match="dataset_role"):
        build_dataset_manifest({**META, "dataset_role": "production"}, ROWS)
    with pytest.raises(ValueError, match="non-empty sequence"):
        build_dataset_manifest(META, [])


def test_rejects_non_scalar_or_non_finite_target():
    for target in (None, {"goals": 2}, [2], float("nan"), float("inf")):
        rows = deepcopy(ROWS)
        rows[0]["target"] = target
        with pytest.raises(ValueError):
            build_dataset_manifest(META, rows)


def test_verifier_rejects_tampered_manifest_and_row_count():
    manifest = build_dataset_manifest(META, ROWS)
    tampered = deepcopy(manifest)
    tampered["rows"][0]["target"] = 99
    with pytest.raises(ValueError, match="fingerprint mismatch"):
        verify_dataset_manifest(tampered)
    tampered = deepcopy(manifest)
    tampered["row_count"] = 100
    with pytest.raises(ValueError, match="row_count mismatch"):
        verify_dataset_manifest(tampered)


def test_verifier_rejects_noncanonical_row_order():
    manifest = build_dataset_manifest(META, ROWS)
    manifest["rows"].reverse()
    with pytest.raises(ValueError):
        verify_dataset_manifest(manifest)



def test_rejects_non_string_dataset_role():
    with pytest.raises(ValueError, match="dataset_role"):
        build_dataset_manifest({**META, "dataset_role": ["train"]}, ROWS)


def test_verifier_rejects_boolean_row_count():
    manifest = build_dataset_manifest(META, ROWS)
    manifest["row_count"] = True
    with pytest.raises(ValueError, match="row_count mismatch"):
        verify_dataset_manifest(manifest)

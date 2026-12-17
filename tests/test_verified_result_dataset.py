from copy import deepcopy
from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.data.results_verification import ResultSourceTrustPolicy, reconcile_result_sources
from omegaplus_engine.data.verified_result_dataset import (
    build_verified_result_dataset_manifest,
    verify_verified_result_dataset_manifest,
)
UTC = timezone.utc
KICKOFF = datetime(2026, 12, 1, 15, 0, tzinfo=UTC)


def result(source, match_id="fixture-1", retrieved=None):
    return MatchRecord(
        match_id=match_id, kickoff_utc=KICKOFF, competition="Premier Division",
        home_team="Home FC", away_team="Away FC", home_goals=2, away_goals=1,
        source=source, retrieved_at_utc=retrieved or KICKOFF + timedelta(hours=3),
    )


def consensus(match_id="fixture-1"):
    trust = ResultSourceTrustPolicy(
        frozenset({"provider-a", "provider-b"}),
        source_independence_groups={
            "provider-a": "publisher-a", "provider-b": "publisher-b",
        },
    )
    return reconcile_result_sources(
        [result("provider-a", match_id), result("provider-b", match_id,
         retrieved=KICKOFF + timedelta(hours=4))],
        trust,
    )


def test_manifest_binds_consensus_fingerprints_and_publisher_groups():
    item = consensus()
    manifest = build_verified_result_dataset_manifest([item], dataset_version="results-2026-12")
    assert manifest["row_count"] == 1
    assert manifest["result_consensus_evidence"][0]["consensus_fingerprint"] == item.consensus_fingerprint
    assert manifest["result_consensus_evidence"][0]["source_independence_groups"] == [
        {"source_id": "provider-a", "publisher_group": "publisher-a"},
        {"source_id": "provider-b", "publisher_group": "publisher-b"},
    ]
    assert manifest["dataset_fingerprint"].startswith("sha256:")
    verify_verified_result_dataset_manifest(
        manifest, [item], dataset_version="results-2026-12"
    )


def test_manifest_is_order_independent_and_version_bound():
    first, second = consensus("fixture-a"), consensus("fixture-b")
    a = build_verified_result_dataset_manifest([first, second], dataset_version="v1")
    b = build_verified_result_dataset_manifest([second, first], dataset_version="v1")
    assert a == b
    assert a["dataset_fingerprint"] != build_verified_result_dataset_manifest(
        [first, second], dataset_version="v2"
    )["dataset_fingerprint"]


def test_manifest_rejects_duplicate_fixtures_and_tampering():
    item = consensus()
    with pytest.raises(ValueError, match="duplicate consensus fixture"):
        build_verified_result_dataset_manifest([item, item], dataset_version="v1")
    manifest = build_verified_result_dataset_manifest([item], dataset_version="v1")
    altered = deepcopy(manifest)
    altered["result_consensus_evidence"][0]["source_independence_groups"][0]["publisher_group"] = "forged"
    with pytest.raises(ValueError, match="does not match"):
        verify_verified_result_dataset_manifest(altered, [item], dataset_version="v1")


def test_manifest_rejects_empty_and_non_consensus_inputs():
    with pytest.raises(ValueError, match="at least one"):
        build_verified_result_dataset_manifest([], dataset_version="v1")
    with pytest.raises(ValueError, match="VerifiedResultConsensus"):
        build_verified_result_dataset_manifest([object()], dataset_version="v1")

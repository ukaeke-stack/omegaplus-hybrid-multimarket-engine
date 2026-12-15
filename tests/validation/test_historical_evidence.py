import pytest

from omegaplus_engine.validation.historical_evidence import audit_historical_evidence


def observation(source="provider_a", home=2, away=1, state="verified", ref="https://evidence.test/match/1"):
    return {
        "match_id": "match-1",
        "source_id": source,
        "home_goals": home,
        "away_goals": away,
        "evidence_status": state,
        "evidence_ref": ref,
    }


def test_corroborates_only_two_reviewed_independent_groups_with_verified_evidence():
    report = audit_historical_evidence(
        [observation(), observation(source="provider_b")],
        reviewed_provider_groups={"provider_a": "group-a", "provider_b": "group-b"},
    )
    assert report["results"][0]["status"] == "corroborated"
    assert report["corroborated_match_count"] == 1
    assert report["forecast_weighting_applied"] is False
    assert report["records_modified_or_removed"] is False


def test_different_labels_in_same_provider_group_are_not_independent():
    report = audit_historical_evidence(
        [observation(), observation(source="provider_b")],
        reviewed_provider_groups={"provider_a": "network-x", "provider_b": "network-x"},
    )
    assert report["results"][0]["status"] == "insufficient_independent_sources"
    assert report["results"][0]["reviewed_provider_group_count"] == 1


def test_unknown_provider_relationship_is_not_assumed_independent():
    report = audit_historical_evidence(
        [observation(), observation(source="provider_b")],
        reviewed_provider_groups={"provider_a": "group-a"},
    )
    assert report["results"][0]["status"] == "provider_independence_unknown"
    assert report["results"][0]["unknown_provider_sources"] == ["provider_b"]


def test_conflicting_scores_are_isolated():
    report = audit_historical_evidence(
        [observation(), observation(source="provider_b", home=1, away=1)],
        reviewed_provider_groups={"provider_a": "group-a", "provider_b": "group-b"},
    )
    assert report["results"][0]["status"] == "conflicting_observations"
    assert report["results"][0]["observed_scores"] == [[1, 1], [2, 1]]


@pytest.mark.parametrize("state,ref", [
    ("unverified", "https://evidence.test/match/1"),
    ("missing", ""),
])
def test_unverified_or_missing_evidence_never_corroborates(state, ref):
    report = audit_historical_evidence(
        [observation(state=state, ref=ref), observation(source="provider_b")],
        reviewed_provider_groups={"provider_a": "group-a", "provider_b": "group-b"},
    )
    assert report["results"][0]["status"] == "evidence_not_verified"


def test_duplicate_observations_from_one_source_do_not_create_independence():
    report = audit_historical_evidence(
        [observation(), observation()],
        reviewed_provider_groups={"provider_a": "group-a"},
    )
    assert report["results"][0]["observation_count"] == 2
    assert report["results"][0]["status"] == "insufficient_independent_sources"


@pytest.mark.parametrize("field,value", [
    ("home_goals", True), ("home_goals", -1), ("away_goals", 1.5),
])
def test_rejects_invalid_score_values(field, value):
    item = observation()
    item[field] = value
    with pytest.raises(ValueError, match="non-negative integer"):
        audit_historical_evidence([item])


def test_rejects_invalid_registry_and_observation_contracts():
    with pytest.raises(ValueError, match="must be a mapping"):
        audit_historical_evidence([], reviewed_provider_groups=[])
    with pytest.raises(ValueError, match="non-empty string"):
        audit_historical_evidence([observation() | {"match_id": " "}])
    with pytest.raises(ValueError, match="unsupported"):
        audit_historical_evidence([observation(state="approved")])
    with pytest.raises(ValueError, match="verified evidence requires"):
        audit_historical_evidence([observation(ref="")])


def test_verified_evidence_requires_a_reference():
    with pytest.raises(ValueError, match="verified evidence requires evidence_ref"):
        audit_historical_evidence([observation(ref="")])

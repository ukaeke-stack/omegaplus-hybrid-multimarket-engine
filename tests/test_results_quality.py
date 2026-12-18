from omegaplus_engine.data.results_quality import audit_result_observations


def observation(**overrides):
    row = {
        "match_id": "api-football:12",
        "kickoff_utc": "2026-12-18T15:00:00Z",
        "competition": "Example League",
        "home_team": "Home FC",
        "away_team": "Away FC",
        "home_goals": 2,
        "away_goals": 1,
        "source": "api-football",
        "retrieved_at_utc": "2026-12-18T18:00:00Z",
        "observation_fingerprint": "sha256:abc",
    }
    row.update(overrides)
    return row


def test_clean_result_observation_has_no_findings():
    report = audit_result_observations([observation()])
    assert report["status"] == "clean"
    assert report["finding_count"] == 0
    assert report["mutations_performed"] == 0


def test_flags_conflicting_scores_for_same_match():
    report = audit_result_observations([
        observation(),
        observation(home_goals=3, observation_fingerprint="sha256:def"),
    ])
    assert "conflicting_result_observations" in report["finding_codes"]


def test_flags_invalid_timestamps_and_goal_values():
    report = audit_result_observations([
        observation(kickoff_utc="2026-12-18T15:00:00"),
        observation(match_id="api-football:13", home_goals=-1),
    ])
    assert "invalid_or_naive_timestamp" in report["finding_codes"]
    assert "invalid_goal_value" in report["finding_codes"]


def test_flags_retrieval_before_kickoff():
    report = audit_result_observations([
        observation(retrieved_at_utc="2026-12-18T14:00:00Z"),
    ])
    assert "retrieved_before_kickoff" in report["finding_codes"]


def test_flags_same_match_id_with_conflicting_fixture_identity():
    report = audit_result_observations([
        observation(),
        observation(kickoff_utc="2026-12-19T15:00:00Z"),
    ])
    assert "conflicting_match_identity" in report["finding_codes"]


def test_flags_cross_provider_score_conflict_for_same_fixture():
    report = audit_result_observations([
        observation(match_id="provider-a:12", source="provider-a"),
        observation(
            match_id="provider-b:99",
            source="provider-b",
            home_goals=3,
            observation_fingerprint="sha256:other",
        ),
    ])
    assert "cross_provider_fixture_score_conflict" in report["finding_codes"]


def test_does_not_flag_cross_provider_fixture_when_scores_agree():
    report = audit_result_observations([
        observation(match_id="provider-a:12", source="provider-a"),
        observation(match_id="provider-b:99", source="provider-b"),
    ])
    assert "cross_provider_fixture_score_conflict" not in report["finding_codes"]



def test_equivalent_offset_kickoffs_share_canonical_fixture_identity():
    report = audit_result_observations([
        observation(match_id="provider-a:12", source="provider-a"),
        observation(
            match_id="provider-b:99",
            source="provider-b",
            kickoff_utc="2026-12-18T16:00:00+01:00",
            home_goals=3,
            observation_fingerprint="sha256:offset",
        ),
    ])
    assert "cross_provider_fixture_score_conflict" in report["finding_codes"]


def test_equivalent_offset_kickoffs_do_not_create_false_match_identity_conflict():
    report = audit_result_observations([
        observation(),
        observation(
            kickoff_utc="2026-12-18T16:00:00+01:00",
            observation_fingerprint="sha256:offset",
        ),
    ])
    assert "conflicting_match_identity" not in report["finding_codes"]



def test_flags_whitespace_only_identity_fields():
    report = audit_result_observations([
        observation(home_team="   "),
    ])
    assert "invalid_identity_fields" in report["finding_codes"]
    finding = next(
        item for item in report["findings"]
        if item["code"] == "invalid_identity_fields"
    )
    assert finding["fields"] == ["home_team"]


def test_flags_non_string_identity_fields():
    report = audit_result_observations([
        observation(competition=123),
    ])
    assert "invalid_identity_fields" in report["finding_codes"]


def test_malformed_identity_does_not_create_false_cross_provider_conflict():
    report = audit_result_observations([
        observation(match_id="provider-a:12", source="provider-a"),
        observation(
            match_id="   ", source="provider-b", home_goals=4,
            observation_fingerprint="sha256:other",
        ),
    ])
    assert "invalid_identity_fields" in report["finding_codes"]
    assert "cross_provider_fixture_score_conflict" not in report["finding_codes"]

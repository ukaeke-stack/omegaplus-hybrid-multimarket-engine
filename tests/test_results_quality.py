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

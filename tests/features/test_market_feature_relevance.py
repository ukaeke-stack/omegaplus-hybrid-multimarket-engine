import copy
import pytest

from omegaplus_engine.features.market_feature_relevance import audit_market_feature_relevance


def _rows():
    rows = []
    for i in range(40):
        over = int(i >= 20)
        btts = int(i % 4 in (0, 1))
        rows.append({
            "row_id": f"m{i}",
            "features": {"attacking_intensity": float(i), "home_bias": float(over * 3),
                         "noise": float((i * 13) % 17), "sparse": None if i < 5 else float(i % 7)},
            "targets": {"over_2_5": over, "both_teams_to_score": btts},
        })
    return rows


def test_market_associations_are_ranked_independently():
    report = audit_market_feature_relevance(_rows())
    assert [m["market_id"] for m in report["markets"]] == ["both_teams_to_score", "over_2_5"]
    over = next(m for m in report["markets"] if m["market_id"] == "over_2_5")
    ranked = over["ranked_feature_associations"]
    # home_bias is perfectly associated with this target; attacking_intensity
    # is strongly but not perfectly associated in this synthetic dataset.
    assert [item["feature"] for item in ranked[:2]] == ["home_bias", "attacking_intensity"]
    assert ranked[0]["absolute_association"] == 1.0
    assert ranked[1]["absolute_association"] == 0.86629616
    assert over["target_class_counts"] == {"0": 20, "1": 20}


def test_deterministic_and_non_mutating():
    data = _rows()
    before = copy.deepcopy(data)
    first = audit_market_feature_relevance(data)
    second = audit_market_feature_relevance(data)
    assert first["report_fingerprint"] == second["report_fingerprint"]
    assert data == before
    assert first["held_out_data_used"] is False


def test_insufficient_class_support_is_reported():
    data = _rows()[:12]
    for row in data:
        row["targets"]["over_2_5"] = 0
    report = audit_market_feature_relevance(data, market_ids=["over_2_5"], minimum_class_samples=2)
    market = report["markets"][0]
    assert market["ranked_feature_associations"] == []
    assert market["insufficient_evidence"]


@pytest.mark.parametrize("bad_target", [True, 2, "1", float("nan")])
def test_non_binary_targets_rejected(bad_target):
    data = _rows()
    data[0]["targets"]["over_2_5"] = bad_target
    with pytest.raises(ValueError, match="target"):
        audit_market_feature_relevance(data)


def test_unknown_market_and_duplicate_rows_rejected():
    data = _rows()
    data[0]["targets"]["made_up_market"] = 1
    with pytest.raises(KeyError):
        audit_market_feature_relevance(data)
    data = _rows()
    data[1]["row_id"] = data[0]["row_id"]
    with pytest.raises(ValueError, match="row_id"):
        audit_market_feature_relevance(data)

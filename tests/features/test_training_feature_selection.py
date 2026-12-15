import copy
import pytest
from omegaplus_engine.features.training_feature_selection import audit_training_feature_selection

def rows():
    return [{"row_id":str(i),"features":{"shots":i,"scaled":i*2,"constant":4,
        "sparse":None if i<4 else i,"independent":(i*7)%5}} for i in range(12)]

def test_quality_and_multicollinearity_flags():
    report=audit_training_feature_selection(rows())
    diag={x["feature"]:x for x in report["feature_diagnostics"]}
    assert "constant" in diag["constant"]["review_flags"]
    assert "high_missingness" in diag["sparse"]["review_flags"]
    assert any({p["left"],p["right"]}=={"shots","scaled"} for p in report["high_correlation_pairs"])

def test_deterministic_and_non_mutating_training_only_report():
    data=rows(); before=copy.deepcopy(data)
    a=audit_training_feature_selection(data); b=audit_training_feature_selection(data)
    assert a["report_fingerprint"]==b["report_fingerprint"] and data==before
    assert a["held_out_data_used"] is False and a["target_association_used"] is False

def test_spearman_monotonic_relationship():
    data=[{"row_id":str(i),"features":{"x":i,"curve":i*i}} for i in range(10)]
    report=audit_training_feature_selection(data,correlation_method="spearman")
    assert any({p["left"],p["right"]}=={"x","curve"} for p in report["high_correlation_pairs"])

@pytest.mark.parametrize("kwargs",[{"correlation_threshold":1.1},{"near_constant_dominance":-0.1},
    {"maximum_missingness":float("nan")},{"minimum_pairwise_samples":2},{"correlation_method":"kendall"}])
def test_invalid_options_rejected(kwargs):
    with pytest.raises(ValueError): audit_training_feature_selection(rows(),**kwargs)

def test_invalid_rows_and_values_rejected():
    data=rows(); data[1]["row_id"]=data[0]["row_id"]
    with pytest.raises(ValueError,match="row_id"): audit_training_feature_selection(data)
    data=rows(); data[0]["features"]["shots"]=float("inf")
    with pytest.raises(ValueError,match="finite"): audit_training_feature_selection(data)
    with pytest.raises(ValueError,match="training_rows"): audit_training_feature_selection([])

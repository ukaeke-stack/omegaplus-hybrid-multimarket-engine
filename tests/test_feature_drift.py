from datetime import datetime,timedelta,timezone
import hashlib,json,sqlite3
import pytest
from omegaplus_engine.learning.drift_detection import FeatureDriftRegistry,assess_feature_drift,create_feature_profile

NOW=datetime(2026,12,17,12,tzinfo=timezone.utc)
def profile(pid,start,end,counts,missing=0):
    return create_feature_profile(profile_id=pid,market_id="over_2_5",feature_version="features-v1",
        window_start_utc=start,window_end_utc=end,sample_count=100,features={
        "recent_goals_avg":{"bin_edges":[0,1,2,3,4],"bin_counts":counts,"missing_count":missing},
        "home_form":{"bin_edges":[0,1,2],"bin_counts":[50,50-missing],"missing_count":missing}})
def pair():
    return (profile("reference",NOW-timedelta(days=30),NOW-timedelta(days=20),[25,25,25,25]),
            profile("current",NOW-timedelta(days=10),NOW-timedelta(days=1),[5,5,40,50]))
def test_distribution_shift_detected_research_only():
    report=assess_feature_drift(*pair(),assessed_at_utc=NOW)
    assert report["drift_detected"] and "recent_goals_avg" in report["drifted_features"]
    assert report["retraining_triggered"] is False and report["champion_changed"] is False
    assert report["forecasting_authorized"] is False
def test_stable_distribution_not_flagged():
    a=profile("ref",NOW-timedelta(days=30),NOW-timedelta(days=20),[25,25,25,25])
    b=profile("cur",NOW-timedelta(days=10),NOW-timedelta(days=1),[25,25,25,25])
    assert not assess_feature_drift(a,b,assessed_at_utc=NOW)["drift_detected"]
def test_missingness_shift_detected():
    a=profile("ref",NOW-timedelta(days=30),NOW-timedelta(days=20),[50,50,0,0],0)
    b=profile("cur",NOW-timedelta(days=10),NOW-timedelta(days=1),[40,40,0,0],20)
    r=assess_feature_drift(a,b,assessed_at_utc=NOW,psi_threshold=10)
    assert r["feature_results"]["recent_goals_avg"]["drift_detected"]
def test_tampered_profile_rejected():
    a,b=pair(); b["sample_count"]=101
    with pytest.raises(ValueError,match="fingerprint mismatch"): assess_feature_drift(a,b,assessed_at_utc=NOW)
def test_overlapping_windows_rejected():
    a,_=pair(); b=profile("overlap",NOW-timedelta(days=21),NOW-timedelta(days=1),[25,25,25,25])
    with pytest.raises(ValueError,match="without overlap"): assess_feature_drift(a,b,assessed_at_utc=NOW)
def test_incompatible_bins_rejected():
    a,b=pair(); b["features"]["recent_goals_avg"]["bin_edges"]=[0,2,4]
    payload={k:v for k,v in b.items() if k!="profile_fingerprint"}
    b["profile_fingerprint"]=hashlib.sha256(json.dumps(payload,sort_keys=True,separators=(",",":"),ensure_ascii=False,allow_nan=False).encode()).hexdigest()
    with pytest.raises(ValueError,match="histogram invalid|bin edges must match"): assess_feature_drift(a,b,assessed_at_utc=NOW)
def test_histogram_must_cover_population():
    with pytest.raises(ValueError,match="sum to sample_count"):
        create_feature_profile(profile_id="bad",market_id="m",feature_version="v1",
            window_start_utc=NOW-timedelta(days=2),window_end_utc=NOW-timedelta(days=1),
            sample_count=100,features={"x":{"bin_edges":[0,1,2],"bin_counts":[20,20],"missing_count":0}})
def test_registry_append_only_idempotent():
    report=assess_feature_drift(*pair(),assessed_at_utc=NOW); registry=FeatureDriftRegistry()
    try:
        assert registry.record(report)==report["report_id"]; registry.record(report)
        assert len(registry.records())==1
        with pytest.raises(sqlite3.IntegrityError,match="append-only"): registry._db.execute("DELETE FROM drift_reports")
    finally: registry.close()
def test_registry_rejects_modified_report():
    report=assess_feature_drift(*pair(),assessed_at_utc=NOW); report["drift_detected"]=False
    registry=FeatureDriftRegistry()
    try:
        with pytest.raises(ValueError,match="fingerprint mismatch"): registry.record(report)
    finally: registry.close()

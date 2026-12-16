"""Research-only feature-distribution drift monitoring using fixed histograms."""
from __future__ import annotations
from collections.abc import Mapping
from datetime import datetime, timezone
import hashlib, json, math, re, sqlite3
from pathlib import Path
from typing import Any

_SHA = re.compile(r"[0-9a-f]{64}")
PROFILE_SCHEMA = "omegaplus-feature-profile-v1"
REPORT_SCHEMA = "omegaplus-feature-drift-report-v1"

def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)

def aware(value, field):
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    return value.astimezone(timezone.utc)

def parse_utc(value, field):
    if not isinstance(value, str):
        raise ValueError(f"{field} must be an ISO-8601 timestamp")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"{field} must be an ISO-8601 timestamp") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    return parsed.astimezone(timezone.utc)

def create_feature_profile(*, profile_id, market_id, feature_version, window_start_utc,
                            window_end_utc, sample_count, features):
    for field, value in (("profile_id", profile_id), ("market_id", market_id), ("feature_version", feature_version)):
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{field} must be non-empty")
    if isinstance(sample_count, bool) or not isinstance(sample_count, int) or sample_count < 1:
        raise ValueError("sample_count must be positive")
    start, end = aware(window_start_utc, "window_start_utc"), aware(window_end_utc, "window_end_utc")
    if end <= start:
        raise ValueError("window end must follow start")
    if not isinstance(features, Mapping) or not features:
        raise ValueError("features must be a non-empty mapping")
    normalized = {}
    for name, raw in sorted(features.items()):
        if not isinstance(name, str) or not name.strip() or not isinstance(raw, Mapping):
            raise ValueError("feature names and definitions must be valid")
        edges, counts, missing = raw.get("bin_edges"), raw.get("bin_counts"), raw.get("missing_count")
        if not isinstance(edges, (list, tuple)) or len(edges) < 2:
            raise ValueError(f"{name} requires at least two bin edges")
        if not isinstance(counts, (list, tuple)) or len(counts) != len(edges)-1:
            raise ValueError(f"{name} requires one count per bin")
        edges = [float(x) for x in edges]
        if any(not math.isfinite(x) for x in edges) or any(b <= a for a,b in zip(edges, edges[1:])):
            raise ValueError(f"{name} bin edges must be finite and increasing")
        if any(isinstance(x, bool) or not isinstance(x, int) or x < 0 for x in counts):
            raise ValueError(f"{name} bin counts must be non-negative integers")
        if isinstance(missing, bool) or not isinstance(missing, int) or missing < 0:
            raise ValueError(f"{name} missing_count must be non-negative")
        if sum(counts)+missing != sample_count:
            raise ValueError(f"{name} histogram must sum to sample_count")
        normalized[name.strip()] = {"bin_edges": edges, "bin_counts": list(counts), "missing_count": missing}
    payload = {"profile_schema": PROFILE_SCHEMA, "profile_id": profile_id.strip(), "market_id": market_id.strip(),
        "feature_version": feature_version.strip(), "window_start_utc": start.isoformat().replace("+00:00","Z"),
        "window_end_utc": end.isoformat().replace("+00:00","Z"), "sample_count": sample_count, "features": normalized}
    return {**payload, "profile_fingerprint": hashlib.sha256(canonical(payload).encode()).hexdigest()}

def validate_profile(profile, name):
    if not isinstance(profile, Mapping):
        raise ValueError(f"{name} must be a mapping")
    data = dict(profile)
    expected = {"profile_schema","profile_id","market_id","feature_version","window_start_utc","window_end_utc","sample_count","features","profile_fingerprint"}
    if set(data) != expected or data.get("profile_schema") != PROFILE_SCHEMA:
        raise ValueError(f"{name} schema mismatch")
    supplied = data.pop("profile_fingerprint")
    if not isinstance(supplied,str) or not _SHA.fullmatch(supplied) or hashlib.sha256(canonical(data).encode()).hexdigest() != supplied:
        raise ValueError(f"{name} fingerprint mismatch")
    data["profile_fingerprint"] = supplied
    start,end = parse_utc(data["window_start_utc"],name),parse_utc(data["window_end_utc"],name)
    if end <= start or isinstance(data["sample_count"],bool) or not isinstance(data["sample_count"],int) or data["sample_count"] < 1:
        raise ValueError(f"{name} window or sample_count invalid")
    if not isinstance(data["features"],Mapping) or not data["features"]:
        raise ValueError(f"{name} features invalid")
    for feature, stats in data["features"].items():
        edges,counts,missing = stats.get("bin_edges"),stats.get("bin_counts"),stats.get("missing_count")
        if not isinstance(edges,list) or len(edges)<2 or not isinstance(counts,list) or len(counts)!=len(edges)-1:
            raise ValueError(f"{name}.{feature} histogram invalid")
        if any(not isinstance(x,(int,float)) or isinstance(x,bool) or not math.isfinite(x) for x in edges) or any(b<=a for a,b in zip(edges,edges[1:])):
            raise ValueError(f"{name}.{feature} edges invalid")
        if any(isinstance(x,bool) or not isinstance(x,int) or x<0 for x in counts) or isinstance(missing,bool) or not isinstance(missing,int) or missing<0 or sum(counts)+missing != data["sample_count"]:
            raise ValueError(f"{name}.{feature} counts invalid")
    return data

def psi(reference, current, smoothing):
    n = len(reference)
    rp = [(x+smoothing)/(sum(reference)+smoothing*n) for x in reference]
    cp = [(x+smoothing)/(sum(current)+smoothing*n) for x in current]
    return sum((c-r)*math.log(c/r) for r,c in zip(rp,cp))

def assess_feature_drift(reference_profile, current_profile, *, assessed_at_utc,
                          psi_threshold=0.20, missing_rate_delta_threshold=0.05, smoothing=0.5):
    ref,cur = validate_profile(reference_profile,"reference_profile"),validate_profile(current_profile,"current_profile")
    assessed = aware(assessed_at_utc,"assessed_at_utc")
    for name,value in (("psi_threshold",psi_threshold),("missing_rate_delta_threshold",missing_rate_delta_threshold),("smoothing",smoothing)):
        if isinstance(value,bool) or not isinstance(value,(int,float)) or not math.isfinite(float(value)):
            raise ValueError(f"{name} must be finite")
    if psi_threshold<0 or not 0<=missing_rate_delta_threshold<=1 or smoothing<=0:
        raise ValueError("invalid drift thresholds or smoothing")
    if ref["profile_id"]==cur["profile_id"] or ref["market_id"]!=cur["market_id"] or ref["feature_version"]!=cur["feature_version"]:
        raise ValueError("profiles must differ and share market and feature version")
    rs,re = parse_utc(ref["window_start_utc"],"reference"),parse_utc(ref["window_end_utc"],"reference")
    cs,ce = parse_utc(cur["window_start_utc"],"current"),parse_utc(cur["window_end_utc"],"current")
    if cs<re or ce<=re:
        raise ValueError("current profile window must follow reference without overlap")
    if assessed<ce:
        raise ValueError("assessment cannot precede current window end")
    if set(ref["features"])!=set(cur["features"]):
        raise ValueError("feature sets must match")
    results={}
    for name in sorted(ref["features"]):
        a,b=ref["features"][name],cur["features"][name]
        if a["bin_edges"]!=b["bin_edges"]:
            raise ValueError(f"{name} bin edges must match")
        score=psi(a["bin_counts"],b["bin_counts"],float(smoothing))
        am=a["missing_count"]/ref["sample_count"]; bm=b["missing_count"]/cur["sample_count"]
        delta=abs(bm-am)
        results[name]={"psi":round(score,10),"reference_missing_rate":am,"current_missing_rate":bm,
            "missing_rate_delta":delta,"drift_detected":score>=psi_threshold or delta>=missing_rate_delta_threshold}
    drifted=[k for k,v in results.items() if v["drift_detected"]]
    payload={"report_schema":REPORT_SCHEMA,"market_id":cur["market_id"],"feature_version":cur["feature_version"],
        "reference_profile_id":ref["profile_id"],"current_profile_id":cur["profile_id"],
        "reference_profile_fingerprint":ref["profile_fingerprint"],"current_profile_fingerprint":cur["profile_fingerprint"],
        "assessed_at_utc":assessed.isoformat().replace("+00:00","Z"),"psi_threshold":float(psi_threshold),
        "missing_rate_delta_threshold":float(missing_rate_delta_threshold),"feature_results":results,
        "drift_detected":bool(drifted),"drifted_features":drifted,"research_only":True,
        "retraining_triggered":False,"model_fit_executed":False,"champion_changed":False,
        "forecasting_authorized":False,"production_authorized":False,
        "limitations":["PSI detects binned covariate shift, not predictive-performance degradation.",
        "Histogram provenance, point-in-time validity, and bin coverage are caller-attested.",
        "No raw rows, labels, holdouts, fitting, retraining, promotion, or deployment are accessed."]}
    fingerprint=hashlib.sha256(canonical(payload).encode()).hexdigest()
    return {**payload,"report_id":"drift_"+fingerprint[:24],"report_fingerprint":fingerprint}

class FeatureDriftRegistry:
    """Append-only SQLite ledger for fingerprinted drift reports."""
    def __init__(self,database=":memory:"):
        self._db=sqlite3.connect(str(database),isolation_level=None,check_same_thread=False)
        self._db.row_factory=sqlite3.Row
        self._db.execute("CREATE TABLE IF NOT EXISTS drift_reports (report_id TEXT PRIMARY KEY, report_fingerprint TEXT NOT NULL, report_json TEXT NOT NULL, recorded_at_utc TEXT NOT NULL)")
        self._db.executescript("""
        CREATE TRIGGER IF NOT EXISTS drift_no_update BEFORE UPDATE ON drift_reports BEGIN SELECT RAISE(ABORT,'drift reports are append-only'); END;
        CREATE TRIGGER IF NOT EXISTS drift_no_delete BEFORE DELETE ON drift_reports BEGIN SELECT RAISE(ABORT,'drift reports are append-only'); END;
        """)
    def close(self):
        self._db.close()
    def record(self,report):
        if not isinstance(report,Mapping):
            raise ValueError("report must be a mapping")
        data=dict(report); rid=data.get("report_id"); fp=data.get("report_fingerprint")
        if not isinstance(rid,str) or not isinstance(fp,str) or not _SHA.fullmatch(fp):
            raise ValueError("report identity invalid")
        payload={k:v for k,v in data.items() if k not in {"report_id","report_fingerprint"}}
        if hashlib.sha256(canonical(payload).encode()).hexdigest()!=fp or rid!="drift_"+fp[:24]:
            raise ValueError("report fingerprint mismatch")
        encoded=canonical(data); recorded=parse_utc(data.get("assessed_at_utc"),"assessed_at_utc").isoformat().replace("+00:00","Z")
        self._db.execute("BEGIN IMMEDIATE")
        try:
            row=self._db.execute("SELECT report_fingerprint,report_json FROM drift_reports WHERE report_id=?",(rid,)).fetchone()
            if row:
                if row["report_fingerprint"]!=fp or row["report_json"]!=encoded:
                    raise ValueError("report ID collision")
                self._db.execute("COMMIT"); return rid
            self._db.execute("INSERT INTO drift_reports VALUES (?,?,?,?)",(rid,fp,encoded,recorded))
            self._db.execute("COMMIT"); return rid
        except Exception:
            self._db.execute("ROLLBACK"); raise
    def records(self):
        rows=self._db.execute("SELECT report_json FROM drift_reports ORDER BY recorded_at_utc,report_id").fetchall()
        return tuple(json.loads(row["report_json"]) for row in rows)

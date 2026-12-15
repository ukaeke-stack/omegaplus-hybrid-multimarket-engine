"""Training-only feature quality and multicollinearity diagnostics."""
from __future__ import annotations
from collections.abc import Mapping, Sequence
import hashlib, json, math
from typing import Any

def _fingerprint(value: object) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()

def _number(value: object, field: str) -> float | None:
    if value is None: return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
        raise ValueError(f"{field} must be finite numeric data or null")
    return float(value)

def _ranks(values: list[float]) -> list[float]:
    ordered = sorted(enumerate(values), key=lambda item: item[1]); ranks = [0.0] * len(values); i = 0
    while i < len(ordered):
        j = i + 1
        while j < len(ordered) and ordered[j][1] == ordered[i][1]: j += 1
        rank = ((i + 1) + j) / 2.0
        for k in range(i, j): ranks[ordered[k][0]] = rank
        i = j
    return ranks

def _correlation(x: list[float], y: list[float], method: str) -> float | None:
    if method == "spearman": x, y = _ranks(x), _ranks(y)
    mx, my = sum(x) / len(x), sum(y) / len(y)
    dx, dy = [v - mx for v in x], [v - my for v in y]
    denom = math.sqrt(sum(v*v for v in dx) * sum(v*v for v in dy))
    return None if denom == 0 else sum(a*b for a, b in zip(dx, dy)) / denom

def audit_training_feature_selection(
    training_rows: Sequence[Mapping[str, Any]], *,
    correlation_threshold: float = 0.90,
    near_constant_dominance: float = 0.98,
    maximum_missingness: float = 0.20,
    minimum_pairwise_samples: int = 5,
    correlation_method: str = "pearson",
) -> dict[str, Any]:
    """Use training rows only; held-out partitions are not accepted by this API."""
    for name, value in (("correlation_threshold", correlation_threshold),
                        ("near_constant_dominance", near_constant_dominance),
                        ("maximum_missingness", maximum_missingness)):
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)) or not 0 <= value <= 1:
            raise ValueError(f"{name} must be finite and between zero and one")
    if correlation_method not in {"pearson", "spearman"}: raise ValueError("unsupported correlation_method")
    if isinstance(minimum_pairwise_samples, bool) or not isinstance(minimum_pairwise_samples, int) or minimum_pairwise_samples < 3:
        raise ValueError("minimum_pairwise_samples must be an integer of at least three")
    if not isinstance(training_rows, Sequence) or isinstance(training_rows, (str, bytes)) or not training_rows:
        raise ValueError("training_rows must be a non-empty sequence")
    ids, names, rows = set(), set(), []
    for index, row in enumerate(training_rows):
        if not isinstance(row, Mapping): raise ValueError(f"training_rows[{index}] must be an object")
        row_id, features = row.get("row_id"), row.get("features")
        if not isinstance(row_id, str) or not row_id.strip() or row_id in ids:
            raise ValueError(f"training_rows[{index}].row_id must be unique and non-empty")
        ids.add(row_id)
        if not isinstance(features, Mapping) or not features: raise ValueError(f"training_rows[{index}].features must be a non-empty object")
        names.update(features)
        rows.append({str(k): _number(v, f"training_rows[{index}].features.{k}") for k, v in features.items()})
    names = sorted(names)
    columns = {name: [row.get(name) for row in rows] for name in names}
    diagnostics, recommendations, correlated, insufficient = [], [], [], []
    for name in names:
        vals = columns[name]; observed = [v for v in vals if v is not None]
        missing = (len(vals) - len(observed)) / len(vals); distinct = len(set(observed))
        variance = None; dominance = None; flags = []
        if observed:
            mean = sum(observed) / len(observed)
            variance = sum((v-mean)**2 for v in observed) / len(observed)
            counts = {v: observed.count(v) for v in set(observed)}
            dominance = max(counts.values()) / len(observed)
        if not observed: flags.append("all_missing")
        elif distinct == 1: flags.append("constant")
        elif dominance is not None and dominance >= near_constant_dominance: flags.append("near_constant")
        if missing > maximum_missingness: flags.append("high_missingness")
        if flags: recommendations.append({"feature": name, "review_flags": flags, "action": "manual review; no automatic exclusion"})
        diagnostics.append({"feature": name, "row_count": len(vals), "observed_count": len(observed),
            "missing_rate": round(missing, 8), "distinct_values": distinct,
            "population_variance": None if variance is None else round(variance, 12),
            "dominant_value_share": None if dominance is None else round(dominance, 8), "review_flags": flags})
    for i, left in enumerate(names):
        for right in names[i+1:]:
            pairs = [(a,b) for a,b in zip(columns[left], columns[right]) if a is not None and b is not None]
            if len(pairs) < minimum_pairwise_samples:
                insufficient.append({"left":left,"right":right,"pairwise_samples":len(pairs),"reason":"below_minimum_pairwise_samples"})
                continue
            coef = _correlation([p[0] for p in pairs], [p[1] for p in pairs], correlation_method)
            if coef is not None and abs(coef) >= correlation_threshold:
                correlated.append({"left":left,"right":right,"coefficient":round(coef,8),
                    "absolute_coefficient":round(abs(coef),8),"pairwise_samples":len(pairs),
                    "method":correlation_method,"action":"review redundancy; do not automatically drop either feature"})
    report = {"schema_version":"omegaplus-training-feature-selection-audit-v1",
        "training_row_count":len(rows),"feature_count":len(names),"correlation_method":correlation_method,
        "correlation_threshold":correlation_threshold,"minimum_pairwise_samples":minimum_pairwise_samples,
        "feature_diagnostics":diagnostics,"high_correlation_pairs":correlated,
        "insufficient_pairwise_samples":insufficient,"review_recommendations":recommendations,
        "selection_policy":"diagnostic_only_no_automatic_feature_selection","held_out_data_used":False,
        "target_association_used":False,"model_training_authorized":False,
        "model_evaluation_authorized":False,"forecasting_authorized":False,"production_authorized":False}
    report["report_fingerprint"] = _fingerprint(report)
    return report

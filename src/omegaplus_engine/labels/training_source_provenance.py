"""Structural source-provenance audit for materialized training examples.

Presence and format checks do not establish provider accuracy, independence,
legal rights, or actual source freshness.
"""
from __future__ import annotations

from collections import Counter
from collections.abc import Mapping
from urllib.parse import urlparse
import hashlib
import json
import math
from typing import Any

_SPLITS = ("train", "validation", "test")
_INT_KEYS = ("minimum_distinct_feature_sources_per_split", "minimum_distinct_label_sources_per_split")
_RATE_KEYS = ("maximum_single_feature_source_share", "maximum_single_label_source_share")


def _hash(value: object) -> str:
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _policy(value: Mapping[str, Any]) -> dict[str, Any]:
    required = set(_INT_KEYS + _RATE_KEYS + ("require_https_source_urls",))
    if not isinstance(value, Mapping) or set(value) != required:
        raise ValueError(f"policy must contain exactly: {', '.join(sorted(required))}")
    result: dict[str, Any] = {}
    for key in _INT_KEYS:
        number = value[key]
        if isinstance(number, bool) or not isinstance(number, int) or number < 1:
            raise ValueError(f"{key} must be a positive integer")
        result[key] = number
    for key in _RATE_KEYS:
        number = value[key]
        if isinstance(number, bool) or not isinstance(number, (int, float)) or not math.isfinite(float(number)) or not 0 <= number <= 1:
            raise ValueError(f"{key} must be a finite number between zero and one")
        result[key] = float(number)
    if not isinstance(value["require_https_source_urls"], bool):
        raise ValueError("require_https_source_urls must be boolean")
    result["require_https_source_urls"] = value["require_https_source_urls"]
    return result


def _url_status(value: object, require_https: bool) -> str:
    if not isinstance(value, str) or not value.strip():
        return "missing"
    try:
        parsed = urlparse(value.strip())
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            return "invalid"
        if require_https and parsed.scheme != "https":
            return "non_https"
        return "valid"
    except ValueError:
        return "invalid"


def _record_source(
    record: object,
    *,
    source_counts: Counter[str],
    evidence: Counter[str],
    require_https: bool,
) -> None:
    if not isinstance(record, Mapping):
        evidence["malformed_record"] += 1
        return
    source_id = record.get("source_id")
    if isinstance(source_id, str) and source_id.strip():
        source_counts[source_id.strip()] += 1
    else:
        evidence["missing_source_id"] += 1
    for field in ("availability_evidence_ref", "licence_reference"):
        if not isinstance(record.get(field), str) or not record[field].strip():
            evidence[f"missing_{field}"] += 1
    evidence[f"source_url_{_url_status(record.get('source_url'), require_https)}"] += 1


def audit_training_source_provenance(
    dataset: Mapping[str, Any], *, policy: Mapping[str, Any]
) -> dict[str, Any]:
    """Assess source identity, citation, licence-reference and URL coverage."""
    thresholds = _policy(policy)
    dataset_fp = dataset.get("dataset_fingerprint")
    if not isinstance(dataset_fp, str) or not dataset_fp:
        raise ValueError("dataset must have a non-empty dataset_fingerprint")
    splits = dataset.get("splits")
    if not isinstance(splits, Mapping) or set(splits) != set(_SPLITS):
        raise ValueError("dataset must contain exactly train, validation, and test splits")

    failures: list[str] = []
    split_reports: dict[str, Any] = {}
    all_feature_sources: Counter[str] = Counter()
    all_label_sources: Counter[str] = Counter()
    all_evidence: Counter[str] = Counter()

    for split in _SPLITS:
        rows = splits[split]
        if not isinstance(rows, list) or any(not isinstance(row, Mapping) for row in rows):
            raise ValueError(f"{split} must contain materialized example mappings")
        feature_sources: Counter[str] = Counter()
        label_sources: Counter[str] = Counter()
        evidence: Counter[str] = Counter()
        feature_records = label_records = 0

        for row in rows:
            provenance = row.get("feature_provenance")
            if not isinstance(provenance, Mapping) or not provenance:
                evidence["missing_feature_provenance"] += 1
            else:
                for family, records in provenance.items():
                    if not isinstance(records, list) or not records:
                        evidence["empty_or_malformed_feature_family"] += 1
                        continue
                    for record in records:
                        feature_records += 1
                        _record_source(record, source_counts=feature_sources, evidence=evidence,
                                       require_https=thresholds["require_https_source_urls"])

            label = row.get("label_provenance")
            if not isinstance(label, Mapping):
                evidence["missing_label_provenance"] += 1
            else:
                label_records += 1
                _record_source(label, source_counts=label_sources, evidence=evidence,
                               require_https=thresholds["require_https_source_urls"])

        feature_total, label_total = sum(feature_sources.values()), sum(label_sources.values())
        feature_top = max(feature_sources.values(), default=0) / feature_total if feature_total else 1.0
        label_top = max(label_sources.values(), default=0) / label_total if label_total else 1.0
        checks = {
            "feature_source_diversity": len(feature_sources) >= thresholds["minimum_distinct_feature_sources_per_split"],
            "label_source_diversity": len(label_sources) >= thresholds["minimum_distinct_label_sources_per_split"],
            "feature_source_concentration": feature_top <= thresholds["maximum_single_feature_source_share"],
            "label_source_concentration": label_top <= thresholds["maximum_single_label_source_share"],
            "provenance_fields_complete": not any(key.startswith("missing_") or key.startswith("source_url_") and key != "source_url_valid" or key in ("malformed_record", "empty_or_malformed_feature_family") for key in evidence),
        }
        for key, passed in checks.items():
            if not passed:
                failures.append(f"{split}:{key}_failed")
        split_reports[split] = {
            "example_count": len(rows),
            "feature_provenance_record_count": feature_records,
            "label_provenance_record_count": label_records,
            "distinct_feature_source_count": len(feature_sources),
            "distinct_label_source_count": len(label_sources),
            "feature_source_record_counts": dict(sorted(feature_sources.items())),
            "label_source_record_counts": dict(sorted(label_sources.items())),
            "top_feature_source_share": round(feature_top, 8),
            "top_label_source_share": round(label_top, 8),
            "evidence_gaps": dict(sorted(evidence.items())),
            "checks": checks,
        }
        all_feature_sources.update(feature_sources)
        all_label_sources.update(label_sources)
        all_evidence.update(evidence)

    payload = {
        "source_provenance_schema": "omegaplus-training-source-provenance-v1",
        "dataset_fingerprint": dataset_fp,
        "policy": thresholds,
        "splits": split_reports,
        "distinct_feature_source_count_overall": len(all_feature_sources),
        "distinct_label_source_count_overall": len(all_label_sources),
        "feature_source_record_counts_overall": dict(sorted(all_feature_sources.items())),
        "label_source_record_counts_overall": dict(sorted(all_label_sources.items())),
        "evidence_gaps_overall": dict(sorted(all_evidence.items())),
        "passed": not failures,
        "failures": sorted(set(failures)),
        "provider_accuracy_assessed": False,
        "source_independence_assessed": False,
        "licence_rights_verified": False,
        "source_freshness_verified": False,
        "data_modified": False,
        "model_training_authorized": False,
        "model_evaluation_authorized": False,
        "forecasting_authorized": False,
        "production_ready": False,
        "limitations": [
            "Source identifiers and URLs are recorded claims; this audit does not independently verify providers.",
            "A licence reference being present does not establish permission, scope, or continuing rights.",
            "Multiple source identifiers do not prove independent ownership or independent underlying data.",
            "Timestamp presence is not an assessment of source freshness or publication latency.",
            "No provider accuracy score or trusted-source registry exists in the current dataset contract.",
        ],
    }
    payload["source_provenance_report_fingerprint"] = _hash(payload)
    return payload

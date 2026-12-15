"""Audit dataset source references against an explicitly reviewed provider registry.

This module validates registry evidence and policy gates. It does not contact
providers, authenticate evidence documents, or independently calculate scores.
"""
from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime, timezone
from urllib.parse import urlparse
import hashlib
import json
import math
from typing import Any

_SPLITS = ("train", "validation", "test")
_STATUSES = {"verified", "unverified", "rejected", "suspended"}


def _hash(value: object) -> str:
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _time(value: object, field: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a timezone-aware ISO-8601 timestamp")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"{field} is not a valid ISO-8601 timestamp") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{field} must include a timezone")
    return parsed.astimezone(timezone.utc)


def _policy(value: Mapping[str, Any]) -> dict[str, Any]:
    keys = {
        "minimum_reliability_score",
        "minimum_reliability_sample_size",
        "maximum_reliability_age_days",
        "require_verified_provider",
        "require_domain_match",
    }
    if not isinstance(value, Mapping) or set(value) != keys:
        raise ValueError(f"policy must contain exactly: {', '.join(sorted(keys))}")
    score = value["minimum_reliability_score"]
    if isinstance(score, bool) or not isinstance(score, (int, float)) or not math.isfinite(float(score)) or not 0 <= score <= 1:
        raise ValueError("minimum_reliability_score must be between zero and one")
    for key in ("minimum_reliability_sample_size", "maximum_reliability_age_days"):
        number = value[key]
        if isinstance(number, bool) or not isinstance(number, int) or number < 1:
            raise ValueError(f"{key} must be a positive integer")
    for key in ("require_verified_provider", "require_domain_match"):
        if not isinstance(value[key], bool):
            raise ValueError(f"{key} must be boolean")
    return {
        "minimum_reliability_score": float(score),
        "minimum_reliability_sample_size": value["minimum_reliability_sample_size"],
        "maximum_reliability_age_days": value["maximum_reliability_age_days"],
        "require_verified_provider": value["require_verified_provider"],
        "require_domain_match": value["require_domain_match"],
    }


def _domain(value: object) -> str | None:
    if not isinstance(value, str) or not value.strip():
        return None
    parsed = urlparse(value if "://" in value else f"https://{value}")
    if not parsed.hostname:
        return None
    return parsed.hostname.lower().rstrip(".")


def _matches_domain(url: object, canonical: object) -> bool:
    actual, expected = _domain(url), _domain(canonical)
    return bool(actual and expected and (actual == expected or actual.endswith("." + expected)))


def audit_training_source_registry(
    dataset: Mapping[str, Any],
    *,
    registry: Mapping[str, Any],
    policy: Mapping[str, Any],
    as_of_utc: str,
) -> dict[str, Any]:
    """Check every referenced source against provider, evidence and reliability policy."""
    thresholds = _policy(policy)
    as_of = _time(as_of_utc, "as_of_utc")
    dataset_fp = dataset.get("dataset_fingerprint")
    if not isinstance(dataset_fp, str) or not dataset_fp:
        raise ValueError("dataset must have a non-empty dataset_fingerprint")
    splits = dataset.get("splits")
    if not isinstance(splits, Mapping) or set(splits) != set(_SPLITS):
        raise ValueError("dataset must contain exactly train, validation, and test splits")
    entries = registry.get("sources") if isinstance(registry, Mapping) else None
    if not isinstance(entries, Mapping):
        raise ValueError("registry.sources must be a mapping keyed by source_id")

    references: dict[str, list[dict[str, str]]] = {}
    for split in _SPLITS:
        rows = splits[split]
        if not isinstance(rows, list) or any(not isinstance(row, Mapping) for row in rows):
            raise ValueError(f"{split} must contain materialized example mappings")
        for row in rows:
            feature = row.get("feature_provenance")
            if isinstance(feature, Mapping):
                for family, records in feature.items():
                    if isinstance(records, list):
                        for record in records:
                            if isinstance(record, Mapping) and isinstance(record.get("source_id"), str):
                                references.setdefault(record["source_id"], []).append({
                                    "split": split, "target_match_id": str(row.get("target_match_id", "")),
                                    "kind": "feature", "source_url": str(record.get("source_url", "")),
                                })
            label = row.get("label_provenance")
            if isinstance(label, Mapping) and isinstance(label.get("source_id"), str):
                references.setdefault(label["source_id"], []).append({
                    "split": split, "target_match_id": str(row.get("target_match_id", "")),
                    "kind": "label", "source_url": str(label.get("source_url", "")),
                })

    source_reports: dict[str, Any] = {}
    failures: list[str] = []
    for source_id in sorted(references):
        record = entries.get(source_id)
        issues: list[str] = []
        if not isinstance(record, Mapping):
            issues.append("registry_entry_missing")
            record = {}
        status = record.get("verification_status")
        if status not in _STATUSES:
            issues.append("invalid_verification_status")
        if thresholds["require_verified_provider"] and status != "verified":
            issues.append("provider_not_verified")
        for field in ("provider_id", "provider_name", "canonical_domain"):
            if not isinstance(record.get(field), str) or not record[field].strip():
                issues.append(f"missing_{field}")
        for field in ("identity_evidence_refs", "licence_evidence_refs"):
            refs = record.get(field)
            if not isinstance(refs, list) or not refs or any(not isinstance(item, str) or not item.strip() for item in refs):
                issues.append(f"missing_or_invalid_{field}")

        verified_at = review_expires = None
        try:
            verified_at = _time(record.get("verified_at_utc"), f"{source_id}.verified_at_utc")
            review_expires = _time(record.get("review_expires_at_utc"), f"{source_id}.review_expires_at_utc")
            if verified_at > as_of:
                issues.append("verification_is_future_dated")
            if review_expires <= as_of:
                issues.append("provider_review_expired")
            if review_expires <= verified_at:
                issues.append("review_expiry_not_after_verification")
        except ValueError:
            issues.append("invalid_verification_review_timestamps")

        assessments = record.get("reliability_assessments")
        qualifying: list[dict[str, Any]] = []
        if not isinstance(assessments, list) or not assessments:
            issues.append("reliability_assessment_missing")
        else:
            for assessment in assessments:
                if not isinstance(assessment, Mapping):
                    continue
                score, sample = assessment.get("score"), assessment.get("sample_size")
                if isinstance(score, bool) or not isinstance(score, (int, float)) or not math.isfinite(float(score)) or not 0 <= score <= 1:
                    continue
                if isinstance(sample, bool) or not isinstance(sample, int) or sample < thresholds["minimum_reliability_sample_size"]:
                    continue
                if not all(isinstance(assessment.get(field), str) and assessment[field].strip()
                           for field in ("methodology_id", "evidence_ref")):
                    continue
                try:
                    measured = _time(assessment.get("assessed_at_utc"), f"{source_id}.assessed_at_utc")
                except ValueError:
                    continue
                age_days = (as_of - measured).total_seconds() / 86400
                if 0 <= age_days <= thresholds["maximum_reliability_age_days"] and float(score) >= thresholds["minimum_reliability_score"]:
                    qualifying.append({
                        "score": float(score), "sample_size": sample,
                        "assessed_at_utc": measured.isoformat(),
                        "age_days": round(age_days, 4),
                        "methodology_id": assessment["methodology_id"],
                        "evidence_ref": assessment["evidence_ref"],
                    })
        if not qualifying:
            issues.append("no_reliability_assessment_meets_policy")
        selected = max(qualifying, key=lambda item: (item["assessed_at_utc"], item["sample_size"])) if qualifying else None

        domain_mismatches = []
        for ref in references[source_id]:
            if not _matches_domain(ref["source_url"], record.get("canonical_domain")):
                domain_mismatches.append(ref)
        if thresholds["require_domain_match"] and domain_mismatches:
            issues.append("source_url_domain_mismatch")

        source_reports[source_id] = {
            "provider_id": record.get("provider_id"),
            "provider_name": record.get("provider_name"),
            "verification_status": status,
            "reference_count": len(references[source_id]),
            "references_by_kind": {
                "feature": sum(ref["kind"] == "feature" for ref in references[source_id]),
                "label": sum(ref["kind"] == "label" for ref in references[source_id]),
            },
            "selected_reliability_assessment": selected,
            "domain_mismatch_count": len(domain_mismatches),
            "issues": sorted(set(issues)),
            "passed": not issues,
        }
        failures.extend(f"{source_id}:{issue}" for issue in set(issues))

    payload = {
        "source_registry_audit_schema": "omegaplus-training-source-registry-audit-v1",
        "dataset_fingerprint": dataset_fp,
        "registry_fingerprint": _hash(registry),
        "policy": thresholds,
        "as_of_utc": as_of.isoformat(),
        "referenced_source_count": len(references),
        "sources": source_reports,
        "unreferenced_registry_source_count": len(set(entries) - set(references)),
        "passed": not failures,
        "failures": sorted(set(failures)),
        "provider_identity_independently_authenticated": False,
        "reliability_scores_independently_recomputed": False,
        "licence_rights_legally_verified": False,
        "provider_ownership_independence_verified": False,
        "source_urls_fetched": False,
        "model_training_authorized": False,
        "model_evaluation_authorized": False,
        "forecasting_authorized": False,
        "production_ready": False,
        "limitations": [
            "Registry verification status and evidence references are supplied assertions, not independently authenticated facts.",
            "Reliability scores are accepted only as documented assessments; this audit does not recompute their methodology or correctness.",
            "Licence evidence references do not constitute legal review or permission to use data.",
            "Domain matching checks URL hostnames only; it does not fetch pages or establish provider ownership.",
            "A passing audit is scoped to the supplied dataset, registry snapshot, policy and as-of timestamp.",
        ],
    }
    payload["source_registry_report_fingerprint"] = _hash(payload)
    return payload

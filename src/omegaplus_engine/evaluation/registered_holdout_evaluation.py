"""Protected execution boundary for pre-registered Over 2.5 holdout evaluation."""
from __future__ import annotations
from collections.abc import Callable, Mapping, Sequence
from datetime import datetime, timezone
import json
from omegaplus_engine.evaluation.over25_candidate_comparison import compare_over25_candidates_on_common_holdout
from omegaplus_engine.evaluation.preregistration_ledger import LedgerIntegrityError, PreregistrationLedger

def evaluate_registered_over25_holdout(plan: Mapping, *, ledger: PreregistrationLedger, holdout_loader: Callable[[Mapping], Mapping], fit_cutoffs_utc: Mapping[str, datetime], now_utc: datetime | None = None, evaluator: Callable = compare_over25_candidates_on_common_holdout, evaluator_options: Mapping | None = None) -> dict:
    """Run only after the exact plan is found in a verified append-only ledger."""
    if not isinstance(plan, Mapping):
        raise TypeError("plan must be a mapping")
    if not isinstance(ledger, PreregistrationLedger):
        raise TypeError("ledger must be a PreregistrationLedger")
    if not callable(holdout_loader) or not callable(evaluator):
        raise TypeError("holdout_loader and evaluator must be callable")
    if not isinstance(fit_cutoffs_utc, Mapping):
        raise TypeError("fit_cutoffs_utc must be a mapping")
    ledger_status = ledger.verify()
    if not ledger_status.get("valid"):
        raise LedgerIntegrityError("pre-registration ledger verification failed")
    plan_data = dict(plan)
    plan_id = plan_data.get("plan_id")
    plan_fingerprint = plan_data.get("plan_fingerprint")
    if not isinstance(plan_id, str) or not plan_id:
        raise LedgerIntegrityError("registered plan requires a plan_id")
    if not isinstance(plan_fingerprint, str) or len(plan_fingerprint) != 64:
        raise LedgerIntegrityError("registered plan requires a SHA-256 fingerprint")
    matching = [record for record in ledger.records() if record["plan_id"] == plan_id]
    if len(matching) != 1:
        raise LedgerIntegrityError("exactly one matching pre-registration record is required")
    record = matching[0]
    try:
        stored_plan = json.loads(record["plan_json"])
        registered_at = datetime.fromisoformat(record["registered_at_utc"].replace("Z", "+00:00"))
        holdout_start = datetime.fromisoformat(stored_plan["holdout_start_utc"].replace("Z", "+00:00"))
        holdout_end = datetime.fromisoformat(stored_plan["holdout_end_utc"].replace("Z", "+00:00"))
    except (KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
        raise LedgerIntegrityError("stored pre-registration window is invalid") from exc
    if json.dumps(stored_plan, sort_keys=True, separators=(",", ":"), ensure_ascii=False) != json.dumps(plan_data, sort_keys=True, separators=(",", ":"), ensure_ascii=False) or record["plan_fingerprint"] != plan_fingerprint:
        raise LedgerIntegrityError("supplied plan does not exactly match its registered record")
    if registered_at.tzinfo is None or holdout_start.tzinfo is None or holdout_end.tzinfo is None:
        raise LedgerIntegrityError("registration and holdout timestamps must be timezone-aware")
    if registered_at >= holdout_start:
        raise LedgerIntegrityError("plan was not registered before the holdout window")
    now = datetime.now(timezone.utc) if now_utc is None else now_utc
    if not isinstance(now, datetime) or now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now_utc must be timezone-aware")
    if now.astimezone(timezone.utc) < holdout_end.astimezone(timezone.utc):
        raise LedgerIntegrityError("holdout window has not ended; protected data was not loaded")
    candidate_ids = tuple(plan_data["candidate_ids"])
    if set(fit_cutoffs_utc) != set(candidate_ids):
        raise ValueError("fit_cutoffs_utc must cover exactly the registered candidate family")
    loaded = holdout_loader(dict(plan_data))
    if not isinstance(loaded, Mapping) or set(loaded) != {"dataset_fingerprint", "rows"}:
        raise ValueError("holdout_loader must return dataset_fingerprint and rows only")
    if loaded["dataset_fingerprint"] != plan_data["dataset_fingerprint"]:
        raise LedgerIntegrityError("loaded dataset fingerprint does not match the registered plan")
    rows = loaded["rows"]
    if not isinstance(rows, Sequence) or isinstance(rows, (str, bytes)):
        raise ValueError("loaded holdout rows must be an ordered sequence")
    result = evaluator(rows, candidate_ids=candidate_ids, fit_cutoffs_utc=fit_cutoffs_utc, evaluation_cutoff_utc=holdout_end, minimum_rows=plan_data["minimum_holdout_rows"], **dict(evaluator_options or {}))
    return {"registration_record_hash": record["record_hash"], "registration_sequence": record["sequence"], "registered_plan_fingerprint": plan_fingerprint, "loaded_dataset_fingerprint": loaded["dataset_fingerprint"], "evaluation": result, "status": "registered_holdout_evaluated", "champion_selected": False, "promotion_authorized": False, "forecasting_authorized": False, "production_authorized": False, "limitations": ["The ledger proves that this plan was recorded before its declared holdout start; it cannot prove the caller never accessed holdout data by another route.", "The loader must independently enforce dataset snapshot immutability, source provenance, rights, and point-in-time feature availability.", "Evaluation output is research evidence only and does not select or authorize a champion."]}

from datetime import datetime, timezone
import sqlite3
import pytest

from omegaplus_engine.evaluation.preregistered_plan import create_preregistered_evaluation_plan
from omegaplus_engine.evaluation.preregistration_ledger import LedgerIntegrityError, PreregistrationLedger

UTC = timezone.utc


def make_plan(plan_id="plan-1", registered_at_utc=datetime(2026, 1, 1, tzinfo=UTC)):
    return create_preregistered_evaluation_plan(
        plan_id=plan_id,
        registered_at_utc=registered_at_utc,
        holdout_start_utc=datetime(2027, 1, 1, tzinfo=UTC),
        holdout_end_utc=datetime(2027, 6, 1, tzinfo=UTC),
        candidate_ids=("poisson", "logistic"),
        baseline_candidate_id="poisson",
        candidate_artifact_fingerprints={"poisson": "a" * 64, "logistic": "b" * 64},
        dataset_fingerprint="c" * 64,
        primary_metric="log_loss",
        paired_test_method="paired_block_permutation_v1",
    )


def freeze_clock(monkeypatch, date=datetime(2026, 6, 1, tzinfo=UTC)):
    from omegaplus_engine.evaluation import preregistration_ledger as module
    monkeypatch.setattr(module, "_utc_now", lambda: date)


def test_append_chain_and_verify(tmp_path, monkeypatch):
    freeze_clock(monkeypatch)
    ledger = PreregistrationLedger(tmp_path / "audit.sqlite")
    first = ledger.register(make_plan().to_dict())
    second = ledger.register(make_plan("plan-2").to_dict())
    assert first["sequence"] == 1
    assert second["sequence"] == 2
    assert second["previous_record_hash"] == first["record_hash"]
    assert ledger.verify()["record_count"] == 2


def test_reject_duplicate_plan_id(tmp_path, monkeypatch):
    freeze_clock(monkeypatch)
    ledger = PreregistrationLedger(tmp_path / "audit.sqlite")
    plan = make_plan().to_dict()
    ledger.register(plan)
    with pytest.raises(sqlite3.IntegrityError):
        ledger.register(plan)


def test_reject_registration_after_holdout_begins(tmp_path, monkeypatch):
    freeze_clock(monkeypatch, datetime(2027, 1, 1, tzinfo=UTC))
    ledger = PreregistrationLedger(tmp_path / "audit.sqlite")
    with pytest.raises(LedgerIntegrityError, match="must precede"):
        ledger.register(make_plan().to_dict())


def test_reject_tampered_plan_before_insert(tmp_path, monkeypatch):
    freeze_clock(monkeypatch)
    ledger = PreregistrationLedger(tmp_path / "audit.sqlite")
    plan = make_plan().to_dict()
    plan["primary_metric"] = "brier_score"
    with pytest.raises(LedgerIntegrityError, match="fingerprint mismatch"):
        ledger.register(plan)


def test_database_blocks_update_and_delete(tmp_path, monkeypatch):
    freeze_clock(monkeypatch)
    path = tmp_path / "audit.sqlite"
    ledger = PreregistrationLedger(path)
    ledger.register(make_plan().to_dict())
    with sqlite3.connect(path) as db:
        with pytest.raises(sqlite3.IntegrityError, match="immutable"):
            db.execute("UPDATE preregistration_records SET plan_id='changed'")
        with pytest.raises(sqlite3.IntegrityError, match="immutable"):
            db.execute("DELETE FROM preregistration_records")


def test_verify_detects_owner_level_tampering(tmp_path, monkeypatch):
    freeze_clock(monkeypatch)
    path = tmp_path / "audit.sqlite"
    ledger = PreregistrationLedger(path)
    ledger.register(make_plan().to_dict())
    with sqlite3.connect(path) as db:
        db.execute("DROP TRIGGER preregistration_no_update")
        db.execute("UPDATE preregistration_records SET plan_id='tampered'")
    with pytest.raises(LedgerIntegrityError):
        ledger.verify()


def test_rejects_incomplete_plan_even_with_recomputed_fingerprint(tmp_path, monkeypatch):
    import hashlib
    import json

    freeze_clock(monkeypatch)
    ledger = PreregistrationLedger(tmp_path / "audit.sqlite")
    plan = make_plan().to_dict()
    plan.pop("hypothesis_ids")
    payload = json.dumps(plan, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    plan["plan_fingerprint"] = hashlib.sha256(payload.encode()).hexdigest()
    with pytest.raises(LedgerIntegrityError, match="complete MODEL-18 schema"):
        ledger.register(plan)


def test_rejects_noncanonical_plan_fields_even_with_valid_fingerprint(tmp_path, monkeypatch):
    import hashlib
    import json

    freeze_clock(monkeypatch)
    ledger = PreregistrationLedger(tmp_path / "audit.sqlite")
    plan = make_plan().to_dict()
    plan["unregistered_extension"] = "unexpected"
    payload = {key: value for key, value in plan.items() if key != "plan_fingerprint"}
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    plan["plan_fingerprint"] = hashlib.sha256(encoded.encode()).hexdigest()
    with pytest.raises(LedgerIntegrityError, match="complete MODEL-18 schema"):
        ledger.register(plan)



def test_unicode_plan_fields_round_trip_through_ledger(tmp_path, monkeypatch):
    freeze_clock(monkeypatch)
    ledger = PreregistrationLedger(tmp_path / "audit.sqlite")
    plan = make_plan("plan-café-東京").to_dict()
    ledger.register(plan)
    assert ledger.verify()["record_count"] == 1


def test_verify_normalizes_malformed_stored_timestamp(tmp_path, monkeypatch):
    freeze_clock(monkeypatch)
    path = tmp_path / "audit.sqlite"
    ledger = PreregistrationLedger(path)
    ledger.register(make_plan().to_dict())
    with sqlite3.connect(path) as db:
        db.execute("DROP TRIGGER preregistration_no_update")
        db.execute(
            "UPDATE preregistration_records SET registered_at_utc = ?",
            ("not-a-timestamp",),
        )
    with pytest.raises(LedgerIntegrityError, match="stored ledger registration timestamp is invalid"):
        ledger.verify()



def test_rejects_non_json_plan_values_as_integrity_error(tmp_path, monkeypatch):
    freeze_clock(monkeypatch)
    ledger = PreregistrationLedger(tmp_path / "audit.sqlite")
    plan = make_plan().to_dict()
    plan["unexpected"] = float("nan")
    with pytest.raises(LedgerIntegrityError, match="finite JSON-compatible"):
        ledger.register(plan)



def test_verify_plan_accepts_immutable_plan_and_mapping(tmp_path, monkeypatch):
    freeze_clock(monkeypatch)
    ledger = PreregistrationLedger(tmp_path / "audit.sqlite")
    plan = make_plan("verify-plan")
    ledger.register(plan.to_dict())

    assert ledger.verify_plan(plan)["plan_id"] == "verify-plan"
    assert ledger.verify_plan(plan.to_dict())["plan_id"] == "verify-plan"



def test_rejects_ledger_registration_before_declared_plan_timestamp(tmp_path, monkeypatch):
    freeze_clock(monkeypatch, datetime(2026, 6, 1, tzinfo=UTC))
    ledger = PreregistrationLedger(tmp_path / "audit.sqlite")
    plan = make_plan(
        "future-declaration",
        registered_at_utc=datetime(2026, 7, 1, tzinfo=UTC),
    )
    with pytest.raises(LedgerIntegrityError, match="cannot precede"):
        ledger.register(plan.to_dict())



def test_verify_rejects_stored_ledger_time_before_declared_plan_time(tmp_path, monkeypatch):
    freeze_clock(monkeypatch)
    path = tmp_path / "audit.sqlite"
    ledger = PreregistrationLedger(path)
    ledger.register(make_plan().to_dict())
    with sqlite3.connect(path) as db:
        db.execute("DROP TRIGGER preregistration_no_update")
        db.execute(
            "UPDATE preregistration_records SET registered_at_utc = ?",
            ("2025-12-31T23:59:59Z",),
        )
    with pytest.raises(LedgerIntegrityError, match="predates the plan's declared"):
        ledger.verify()


def test_register_persists_the_validated_mapping_snapshot(tmp_path, monkeypatch):
    from collections.abc import Mapping
    import json

    freeze_clock(monkeypatch)
    plan = make_plan("stable-snapshot").to_dict()

    class ChangingMapping(Mapping):
        def __init__(self, values):
            self.values = values
            self.iterations = 0

        def __iter__(self):
            self.iterations += 1
            return iter(self.values)

        def __len__(self):
            return len(self.values)

        def __getitem__(self, key):
            if self.iterations >= 2 and key == "plan_id":
                return "mutated-after-validation"
            return self.values[key]

    supplied = ChangingMapping(plan)
    ledger = PreregistrationLedger(tmp_path / "snapshot.sqlite")
    record = ledger.register(supplied)

    assert supplied.iterations == 1
    # JSON storage normalizes tuples to arrays; compare the canonical JSON snapshot.
    assert json.loads(record["plan_json"]) == json.loads(json.dumps(plan))
    assert ledger.verify_plan(plan)["plan_id"] == "stable-snapshot"

def test_in_memory_database_persists_across_operations(monkeypatch):
    freeze_clock(monkeypatch)
    ledger = PreregistrationLedger(":memory:")
    first = ledger.register(make_plan().to_dict())
    second = ledger.register(make_plan("plan-2").to_dict())
    assert first["sequence"] == 1
    assert second["sequence"] == 2
    assert ledger.verify()["record_count"] == 2
    assert len(ledger.records()) == 2
    ledger.close()

def test_in_memory_databases_are_isolated(monkeypatch):
    freeze_clock(monkeypatch)
    first = PreregistrationLedger(":memory:")
    second = PreregistrationLedger(":memory:")
    first.register(make_plan().to_dict())
    assert first.verify()["record_count"] == 1
    assert second.verify()["record_count"] == 0
    first.close()
    second.close()

def test_closed_in_memory_ledger_rejects_operations(monkeypatch):
    freeze_clock(monkeypatch)
    ledger = PreregistrationLedger(":memory:")
    ledger.close()
    with pytest.raises(RuntimeError, match="ledger is closed"):
        ledger.verify()

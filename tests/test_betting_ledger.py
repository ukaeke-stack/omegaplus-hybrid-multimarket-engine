from omegaplus_engine.betting.ledger import WagerLedger


def test_reservation_is_idempotent_and_account_scoped(tmp_path):
    ledger = WagerLedger(tmp_path / "wagers.sqlite")
    assert ledger.reserve("alice", "bet-1", {"market": "over_2_5", "stake": "10"})
    assert not ledger.reserve("alice", "bet-1", {"market": "over_2_5", "stake": "10"})
    assert ledger.reserve("bob", "bet-1", {"market": "over_2_5", "stake": "10"})
    assert ledger.get_state("alice", "bet-1") == "reserved"
    assert ledger.get_state("bob", "bet-1") == "reserved"
    assert ledger.verify_audit_chain()


def test_state_machine_rejects_invalid_transitions_and_records_valid_ones(tmp_path):
    ledger = WagerLedger(tmp_path / "wagers.sqlite")
    assert ledger.reserve("alice", "bet-2", {"stake": "5"})
    assert not ledger.transition("alice", "bet-2", "settled")
    assert ledger.transition("alice", "bet-2", "submitted", {"request": "sent"})
    assert ledger.transition("alice", "bet-2", "accepted", {"provider_ref": "opaque-ref"})
    assert ledger.transition("alice", "bet-2", "settled", {"result": "won"})
    assert not ledger.transition("alice", "bet-2", "submitted")
    assert ledger.verify_audit_chain()


def test_ledger_requires_durable_storage(tmp_path):
    import pytest
    with pytest.raises(ValueError):
        WagerLedger(":memory:")

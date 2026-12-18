from decimal import Decimal

from omegaplus_engine.betting.controls import UserBettingSettings
from omegaplus_engine.betting.settings_store import UserBettingSettingsStore


def test_settings_are_isolated_and_audited_across_restart(tmp_path):
    path = tmp_path / "betting.sqlite"
    store = UserBettingSettingsStore(path)
    first = UserBettingSettings(
        user_id="alice", enabled=True, bookmaker="book-a", jurisdiction="NG",
        maximum_stake=Decimal("20"), daily_budget=Decimal("100"),
        daily_loss_limit=Decimal("40"), minimum_confidence=.75,
        allowed_markets=frozenset({"over_2_5"}),
    )
    second = UserBettingSettings(user_id="bob")
    store.save(first)
    store.save(second)

    reopened = UserBettingSettingsStore(path)
    assert reopened.get("alice") == first
    assert reopened.get("bob") == second
    assert reopened.get("carol") is None
    assert reopened.verify_audit_chain()


def test_audit_is_append_only(tmp_path):
    store = UserBettingSettingsStore(tmp_path / "betting.sqlite")
    store.save(UserBettingSettings(user_id="alice"))
    import sqlite3
    with sqlite3.connect(store.path) as db:
        try:
            db.execute("DELETE FROM user_betting_audit")
        except sqlite3.IntegrityError:
            pass
        else:
            raise AssertionError("audit deletion unexpectedly succeeded")
    assert store.verify_audit_chain()

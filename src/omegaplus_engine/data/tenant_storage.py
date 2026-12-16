"""Per-account SQLite routing and tenant-bound forecast/settlement workers."""
from __future__ import annotations
from dataclasses import dataclass
import hashlib
import os
import sqlite3
import threading
from pathlib import Path
from typing import Mapping

from omegaplus_engine.data.verified_result_settlement import VerifiedSettlementAuditStore
from omegaplus_engine.strategy.shadow import ShadowForecastLedger


@dataclass
class AccountStorage:
    account_id: str
    database_path: Path
    ledger: ShadowForecastLedger
    audit_store: VerifiedSettlementAuditStore

    def create_verified_settlement_service(self, *, evidence_stores, normalizers, trust_policy):
        """Bind the verified settlement worker to this account's ledger and audit."""
        from omegaplus_engine.data.verified_result_settlement import VerifiedResultSettlementService
        return VerifiedResultSettlementService(
            evidence_stores=evidence_stores, normalizers=normalizers,
            trust_policy=trust_policy, settlement_ledger=self.ledger,
            audit_store=self.audit_store,
        )

    def close(self):
        self.audit_store.close()
        self.ledger.close()


class TenantStorageRouter:
    """Give each authenticated account a distinct, identity-checked SQLite file.

    A file that exists without matching tenant metadata is rejected. Legacy or
    unowned databases are never implicitly adopted by an account.
    """
    def __init__(self, root: str | Path):
        self.root = Path(root).expanduser().resolve()
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        if not self.root.is_dir():
            raise ValueError("tenant storage root must be a directory")
        try: os.chmod(self.root, 0o700)
        except OSError: pass
        self._lock = threading.RLock()
        self._accounts: dict[str, AccountStorage] = {}

    @staticmethod
    def _account(account_id: str) -> str:
        if (not isinstance(account_id, str) or not account_id.strip()
                or len(account_id) > 256 or any(ord(c) < 32 for c in account_id)):
            raise ValueError("account_id must be a non-empty bounded identifier")
        return account_id.strip()

    def database_path_for(self, account_id: str) -> Path:
        digest = hashlib.sha256(self._account(account_id).encode("utf-8")).hexdigest()
        return self.root / (digest + ".sqlite3")

    @staticmethod
    def _bind_database_identity(path: Path, account: str, *, was_present: bool) -> None:
        digest = hashlib.sha256(account.encode("utf-8")).hexdigest()
        db = sqlite3.connect(path, timeout=30, isolation_level=None)
        try:
            db.execute("BEGIN IMMEDIATE")
            table = db.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='tenant_identity'"
            ).fetchone()
            if table is None:
                if was_present:
                    raise PermissionError("existing tenant database has no ownership metadata")
                db.execute("""
                    CREATE TABLE tenant_identity (
                        singleton INTEGER PRIMARY KEY CHECK(singleton = 1),
                        account_id TEXT NOT NULL,
                        account_digest TEXT NOT NULL
                    )
                """)
                db.execute(
                    "INSERT INTO tenant_identity(singleton, account_id, account_digest) VALUES (1, ?, ?)",
                    (account, digest),
                )
            else:
                row = db.execute(
                    "SELECT account_id, account_digest FROM tenant_identity WHERE singleton=1"
                ).fetchone()
                if row != (account, digest):
                    raise PermissionError("tenant database ownership metadata does not match requested account")
            db.execute("COMMIT")
        except Exception:
            if db.in_transaction:
                db.execute("ROLLBACK")
            raise
        finally:
            db.close()

    def open_account(self, account_id: str) -> AccountStorage:
        account = self._account(account_id)
        with self._lock:
            if account in self._accounts:
                return self._accounts[account]
            path = self.database_path_for(account)
            if path.is_symlink():
                raise PermissionError("tenant database path must not be a symbolic link")
            was_present = path.exists()
            ledger = ShadowForecastLedger(path)
            audit = None
            try:
                audit = VerifiedSettlementAuditStore(path)
                self._bind_database_identity(path, account, was_present=was_present)
                try: os.chmod(path, 0o600)
                except OSError: pass
            except Exception:
                if audit is not None:
                    audit.close()
                ledger.close()
                raise
            storage = AccountStorage(account, path, ledger, audit)
            self._accounts[account] = storage
            return storage

    def run_candidate_shadow_forecast(self, account_id: str, champion_registry,
                                      candidate, benchmark, history, **kwargs):
        """Execute and persist a paired candidate forecast inside one account."""
        from omegaplus_engine.strategy.runtime import run_candidate_shadow_forecast
        storage = self.open_account(account_id)
        return run_candidate_shadow_forecast(
            champion_registry, candidate, benchmark, history,
            ledger=storage.ledger, **kwargs
        )

    def run_active_champion_health_shadow_forecast(self, account_id: str, registry,
                                                    market_id: str, history, **kwargs):
        """Execute and persist champion health monitoring inside one account."""
        from omegaplus_engine.strategy.runtime import run_active_champion_health_shadow_forecast
        storage = self.open_account(account_id)
        return run_active_champion_health_shadow_forecast(
            registry, market_id, history, ledger=storage.ledger, **kwargs
        )

    def create_verified_settlement_service(self, account_id: str, *,
                                           evidence_stores: Mapping,
                                           normalizers: Mapping, trust_policy):
        """Create a settlement worker whose ledger and audit store are tenant-bound."""
        return self.open_account(account_id).create_verified_settlement_service(
            evidence_stores=evidence_stores, normalizers=normalizers,
            trust_policy=trust_policy,
        )

    def close(self):
        with self._lock:
            items = tuple(self._accounts.values())
            self._accounts.clear()
        for item in items:
            item.close()

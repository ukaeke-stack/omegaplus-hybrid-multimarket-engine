"""Per-account SQLite database routing. Legacy shared data is never implicitly assigned."""
from __future__ import annotations
from dataclasses import dataclass
import hashlib, os, threading
from pathlib import Path
from omegaplus_engine.data.verified_result_settlement import VerifiedSettlementAuditStore
from omegaplus_engine.strategy.shadow import ShadowForecastLedger

@dataclass
class AccountStorage:
    account_id: str
    database_path: Path
    ledger: ShadowForecastLedger
    audit_store: VerifiedSettlementAuditStore
    def close(self):
        self.audit_store.close()
        self.ledger.close()

class TenantStorageRouter:
    """Give each authenticated account a separate SQLite database file."""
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

    def open_account(self, account_id: str) -> AccountStorage:
        account = self._account(account_id)
        with self._lock:
            if account in self._accounts: return self._accounts[account]
            path = self.database_path_for(account)
            if path.is_symlink():
                raise PermissionError("tenant database path must not be a symbolic link")
            ledger = ShadowForecastLedger(path)
            try: audit = VerifiedSettlementAuditStore(path)
            except Exception:
                ledger.close()
                raise
            try: os.chmod(path, 0o600)
            except OSError: pass
            storage = AccountStorage(account, path, ledger, audit)
            self._accounts[account] = storage
            return storage

    def close(self):
        with self._lock:
            items = tuple(self._accounts.values())
            self._accounts.clear()
        for item in items: item.close()

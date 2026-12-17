"""Fail-closed local deployment preflight for the tenant scheduler runtime."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import os
import shutil
import stat
import tempfile


@dataclass(frozen=True, slots=True)
class SchedulerDeploymentReadiness:
    ready: bool
    storage_root: str
    lock_database: str
    health_database: str
    available_bytes: int
    required_free_bytes: int
    checks: tuple[str, ...]
    limitations: tuple[str, ...]


class SchedulerDeploymentPreflight:
    """Validate local durable storage assumptions before opening scheduler services.

    This deliberately does not claim to detect every network filesystem. Operators
    must provision a private persistent local volume and use one scheduler host.
    """

    def __init__(self, storage_root: str | Path, *,
                 lock_database: str | Path | None = None,
                 health_database: str | Path | None = None,
                 minimum_free_bytes: int = 100 * 1024 * 1024) -> None:
        if isinstance(minimum_free_bytes, bool) or not isinstance(minimum_free_bytes, int) or minimum_free_bytes < 0:
            raise ValueError("minimum_free_bytes must be a non-negative integer")
        self.storage_root = Path(storage_root).expanduser().absolute()
        self.lock_database = Path(lock_database) if lock_database is not None else self.storage_root / "scheduler-cycle.sqlite3"
        self.health_database = Path(health_database) if health_database is not None else self.storage_root / "scheduler-health.sqlite3"
        if not self.lock_database.is_absolute():
            self.lock_database = self.storage_root / self.lock_database
        if not self.health_database.is_absolute():
            self.health_database = self.storage_root / self.health_database
        self.minimum_free_bytes = minimum_free_bytes

    @staticmethod
    def _reject_symlink_components(path: Path) -> None:
        current = Path(path.anchor)
        for part in path.parts[1:]:
            current = current / part
            if current.is_symlink():
                raise RuntimeError(f"symlink storage path component is not permitted: {current}")

    def check(self) -> SchedulerDeploymentReadiness:
        root = self.storage_root
        self._reject_symlink_components(root)
        if not root.exists() or not root.is_dir():
            raise RuntimeError("scheduler storage root must already exist as a directory")
        root = root.resolve(strict=True)
        metadata = root.stat()
        if hasattr(os, "geteuid") and metadata.st_uid != os.geteuid():
            raise RuntimeError("scheduler storage root must be owned by the service user")
        mode = stat.S_IMODE(metadata.st_mode)
        if mode & 0o077:
            raise RuntimeError("scheduler storage root must not grant group or other permissions")

        lock = self.lock_database.absolute()
        health = self.health_database.absolute()
        self._reject_symlink_components(lock.parent)
        self._reject_symlink_components(health.parent)
        lock_parent = lock.parent.resolve(strict=True)
        health_parent = health.parent.resolve(strict=True)
        if lock_parent != root or health_parent != root:
            raise RuntimeError("scheduler lock and health databases must be directly inside storage_root")
        if lock == health:
            raise RuntimeError("scheduler lock and health databases must use separate files")
        for database in (lock, health):
            if database.exists() and (database.is_symlink() or not database.is_file()):
                raise RuntimeError("scheduler database path must be a regular non-symlink file")

        usage = shutil.disk_usage(root)
        if usage.free < self.minimum_free_bytes:
            raise RuntimeError("scheduler storage has less than the configured minimum free space")

        descriptor, probe_path = tempfile.mkstemp(prefix=".omegaplus-preflight-", dir=root)
        try:
            os.write(descriptor, b"omegaplus-scheduler-preflight")
            os.fsync(descriptor)
        finally:
            os.close(descriptor)
            os.unlink(probe_path)

        return SchedulerDeploymentReadiness(
            ready=True,
            storage_root=str(root),
            lock_database=str(lock),
            health_database=str(health),
            available_bytes=usage.free,
            required_free_bytes=self.minimum_free_bytes,
            checks=(
                "storage_root_exists",
                "storage_root_private_permissions",
                "storage_root_owned_by_service_user",
                "lock_and_health_paths_are_separate",
                "database_paths_are_non_symlink_files",
                "minimum_free_space_available",
                "write_and_fsync_probe_succeeded",
            ),
            limitations=(
                "filesystem locality cannot be reliably inferred on every platform",
                "SQLite coordination is single-host only",
                "persistent volume, backup/restore, encryption and supervisor configuration require external verification",
            ),
        )

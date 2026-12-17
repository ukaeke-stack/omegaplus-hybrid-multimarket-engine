import os
from pathlib import Path

import pytest

from omegaplus_engine.data.scheduler_deployment import SchedulerDeploymentPreflight


def private_root(path: Path) -> Path:
    path.mkdir()
    try:
        os.chmod(path, 0o700)
    except OSError:
        pass
    return path


def test_preflight_accepts_private_writable_storage_and_returns_limitations(tmp_path):
    root = private_root(tmp_path / "runtime")
    result = SchedulerDeploymentPreflight(root, minimum_free_bytes=1).check()
    assert result.ready is True
    assert result.storage_root == str(root.resolve())
    assert result.lock_database != result.health_database
    assert "write_and_fsync_probe_succeeded" in result.checks
    assert any("single-host" in item for item in result.limitations)


def test_preflight_rejects_group_or_world_access(tmp_path):
    root = private_root(tmp_path / "runtime")
    os.chmod(root, 0o750)
    with pytest.raises(RuntimeError, match="group or other"):
        SchedulerDeploymentPreflight(root).check()


def test_preflight_rejects_missing_root_instead_of_creating_it(tmp_path):
    with pytest.raises(RuntimeError, match="already exist"):
        SchedulerDeploymentPreflight(tmp_path / "missing").check()


def test_preflight_rejects_databases_outside_storage_root(tmp_path):
    root = private_root(tmp_path / "runtime")
    outside = private_root(tmp_path / "outside")
    with pytest.raises(RuntimeError, match="directly inside"):
        SchedulerDeploymentPreflight(root, lock_database=outside / "lock.db").check()


def test_preflight_rejects_same_database_for_lock_and_health(tmp_path):
    root = private_root(tmp_path / "runtime")
    same = root / "same.db"
    with pytest.raises(RuntimeError, match="separate files"):
        SchedulerDeploymentPreflight(root, lock_database=same, health_database=same).check()


def test_preflight_rejects_database_symlink(tmp_path):
    root = private_root(tmp_path / "runtime")
    target = root / "target.db"
    target.write_bytes(b"")
    link = root / "scheduler-cycle.sqlite3"
    try:
        link.symlink_to(target)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks unavailable on this platform")
    with pytest.raises(RuntimeError, match="symlink"):
        SchedulerDeploymentPreflight(root).check()


def test_preflight_rejects_insufficient_free_space(tmp_path):
    root = private_root(tmp_path / "runtime")
    with pytest.raises(RuntimeError, match="minimum free space"):
        SchedulerDeploymentPreflight(root, minimum_free_bytes=10**30).check()


def test_preflight_rejects_negative_or_boolean_free_space():
    with pytest.raises(ValueError):
        SchedulerDeploymentPreflight("/tmp", minimum_free_bytes=-1)
    with pytest.raises(ValueError):
        SchedulerDeploymentPreflight("/tmp", minimum_free_bytes=True)


def test_preflight_rejects_broken_database_symlink(tmp_path):
    root = private_root(tmp_path / "runtime")
    link = root / "scheduler-cycle.sqlite3"
    try:
        link.symlink_to(root / "missing-target.db")
    except (OSError, NotImplementedError):
        pytest.skip("symlinks unavailable on this platform")
    with pytest.raises(RuntimeError, match="symlink"):
        SchedulerDeploymentPreflight(root).check()

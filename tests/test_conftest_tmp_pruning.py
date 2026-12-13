from __future__ import annotations

import importlib.util
import os
from pathlib import Path
from types import ModuleType


def _load_root_conftest() -> ModuleType:
    root_conftest_path = Path(__file__).resolve().parents[1] / "conftest.py"
    spec = importlib.util.spec_from_file_location("root_conftest", root_conftest_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


conftest = _load_root_conftest()


def _set_mtime(path: Path, timestamp: float) -> None:
    os.utime(path, (timestamp, timestamp))


def test_prune_stale_pytest_temp_dirs_enforces_age_and_count_and_preserves_other_entries(
    tmp_path: Path,
) -> None:
    temp_root = tmp_path / ".tmp"
    temp_root.mkdir()

    now = 1_800_000_000.0
    max_age = 24 * 60 * 60

    # Preserved non-pytest entries (must never be touched).
    gitkeep = temp_root / ".gitkeep"
    gitkeep.write_text("", encoding="utf-8")
    law_db = temp_root / "law-library-active-20261025.db"
    law_db.write_bytes(b"sqlite-db")
    other_dir = temp_root / "attachments"
    other_dir.mkdir()
    (other_dir / "keep.txt").write_text("keep", encoding="utf-8")
    pytest_regular_file = temp_root / "pytest-not-a-dir.txt"
    pytest_regular_file.write_text("file", encoding="utf-8")

    # 3 recent pytest-* dirs (within 24h) and 2 old pytest-* dirs (> 24h).
    recent_dirs: list[Path] = []
    for idx in range(3):
        d = temp_root / f"pytest-recent-{idx}"
        d.mkdir()
        (d / "sample.txt").write_text("ok", encoding="utf-8")
        _set_mtime(d, now - (idx + 1) * 60)
        recent_dirs.append(d)

    old_dirs: list[Path] = []
    for idx in range(2):
        d = temp_root / f"pytest-old-{idx}"
        d.mkdir()
        (d / "stale.txt").write_text("stale", encoding="utf-8")
        _set_mtime(d, now - max_age - (idx + 1) * 3600)
        old_dirs.append(d)

    # Keep at most 2 newest recent dirs; prune excess recent dir + both expired dirs.
    removed = conftest.prune_stale_pytest_temp_dirs(
        temp_root,
        max_keep=2,
        max_age_seconds=max_age,
        now=now,
    )

    assert set(removed) == {recent_dirs[2], old_dirs[0], old_dirs[1]}
    assert recent_dirs[0].exists()
    assert recent_dirs[1].exists()
    assert not recent_dirs[2].exists()
    assert not old_dirs[0].exists()
    assert not old_dirs[1].exists()

    # Non-pytest entries and files must remain completely intact.
    assert gitkeep.exists()
    assert law_db.exists()
    assert (other_dir / "keep.txt").exists()
    assert pytest_regular_file.exists()


def test_prune_stale_pytest_temp_dirs_ignores_permission_errors(
    tmp_path: Path,
    monkeypatch,
) -> None:
    temp_root = tmp_path / ".tmp"
    temp_root.mkdir()

    now = 1_800_000_000.0
    locked = temp_root / "pytest-locked"
    removable = temp_root / "pytest-removable"
    locked.mkdir()
    removable.mkdir()
    _set_mtime(locked, now - 200_000)
    _set_mtime(removable, now - 200_000)

    original_rmtree = conftest.shutil.rmtree

    def flaky_rmtree(path: Path, *args, **kwargs):
        if Path(path) == locked:
            raise PermissionError("simulated lock from concurrent pytest run")
        return original_rmtree(path, *args, **kwargs)

    monkeypatch.setattr(conftest.shutil, "rmtree", flaky_rmtree)

    removed = conftest.prune_stale_pytest_temp_dirs(
        temp_root,
        max_keep=0,
        max_age_seconds=60,
        now=now,
    )

    assert removed == [removable]
    assert locked.exists()
    assert not removable.exists()


def test_prune_stale_pytest_temp_dirs_respects_exclude_names(tmp_path: Path) -> None:
    temp_root = tmp_path / ".tmp"
    temp_root.mkdir()

    now = 1_800_000_000.0
    current = temp_root / "pytest-current"
    stale = temp_root / "pytest-stale"
    current.mkdir()
    stale.mkdir()
    _set_mtime(current, now - 200_000)
    _set_mtime(stale, now - 200_000)

    removed = conftest.prune_stale_pytest_temp_dirs(
        temp_root,
        max_keep=0,
        max_age_seconds=60,
        now=now,
        exclude_names={"pytest-current"},
    )

    assert removed == [stale]
    assert current.exists()
    assert not stale.exists()

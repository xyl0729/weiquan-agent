from __future__ import annotations

import os
import shutil
import stat
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4


PROJECT_ROOT = Path(__file__).resolve().parent
PYTEST_TEMP_PREFIX = "pytest-"
PYTEST_TEMP_MAX_KEEP = 5
PYTEST_TEMP_MAX_AGE_SECONDS = 24 * 60 * 60


def _clear_readonly_and_retry(func, path: str, _exc: object) -> None:
    try:
        os.chmod(path, stat.S_IWRITE)
    except OSError:
        return
    func(path)


def _remove_tree_best_effort(path: Path) -> bool:
    try:
        if sys.version_info >= (3, 12):
            shutil.rmtree(path, onexc=_clear_readonly_and_retry)
        else:
            shutil.rmtree(path, onerror=_clear_readonly_and_retry)
        return True
    except OSError:
        return False


def prune_stale_pytest_temp_dirs(
    temp_root: Path,
    *,
    max_keep: int = PYTEST_TEMP_MAX_KEEP,
    max_age_seconds: float = PYTEST_TEMP_MAX_AGE_SECONDS,
    now: float | None = None,
    exclude_names: set[str] | frozenset[str] = frozenset(),
) -> list[Path]:
    """Prune stale pytest-* temp directories under temp_root.

    Strictly scoped to direct child directories whose name starts with
    ``pytest-``. Preserves non-matching files/directories (e.g. ``.gitkeep``
    and active databases) and ignores ``OSError``/``PermissionError`` so
    concurrently running pytest sessions never interfere with one another.
    """
    if not temp_root.is_dir():
        return []

    current_time = time.time() if now is None else now
    keep_limit = max(0, max_keep)
    candidates: list[tuple[float, str, Path]] = []

    try:
        with os.scandir(temp_root) as entries:
            for entry in entries:
                name = entry.name
                if not name.startswith(PYTEST_TEMP_PREFIX) or name in exclude_names:
                    continue
                try:
                    if not entry.is_dir(follow_symlinks=False):
                        continue
                    mtime = entry.stat(follow_symlinks=False).st_mtime
                except OSError:
                    continue
                candidates.append((mtime, name, Path(entry.path)))
    except OSError:
        return []

    candidates.sort(key=lambda item: (item[0], item[1]), reverse=True)

    removed: list[Path] = []
    for index, (mtime, _name, path) in enumerate(candidates):
        is_expired = (current_time - mtime) > max_age_seconds
        exceeds_keep_limit = index >= keep_limit
        if not (is_expired or exceeds_keep_limit):
            continue
        if _remove_tree_best_effort(path):
            removed.append(path)

    return removed


def pytest_configure(config) -> None:
    """Keep pytest's temporary files inside this workspace per run."""
    explicit_basetemp = any(
        argument == "--basetemp"
        or argument.startswith("--basetemp=")
        for argument in config.invocation_params.args
    )
    if explicit_basetemp:
        return

    temp_root = PROJECT_ROOT / ".tmp"
    temp_root.mkdir(parents=True, exist_ok=True)
    run_id = (
        f"{datetime.now(timezone.utc):%Y%m%d-%H%M%S}"
        f"-{os.getpid()}-{uuid4().hex[:8]}"
    )
    run_dir = temp_root / f"{PYTEST_TEMP_PREFIX}{run_id}"
    prune_stale_pytest_temp_dirs(temp_root, exclude_names={run_dir.name})
    config.option.basetemp = str(run_dir)

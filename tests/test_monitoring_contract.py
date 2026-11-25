from __future__ import annotations

from datetime import UTC, datetime
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys

import pytest


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "deploy" / "monitoring" / "check-services.sh"
MONITOR_SERVICE = ROOT / "deploy" / "systemd" / "weiquan-monitor.service"
BASH_EXECUTABLE = shutil.which("bash")
if BASH_EXECUTABLE is None and os.name == "nt":
    git_bash = Path(r"C:\Program Files\Git\bin\bash.exe")
    if git_bash.is_file():
        BASH_EXECUTABLE = str(git_bash)


def _bash_path(path: Path) -> str:
    resolved = path.resolve()
    if os.name != "nt":
        return resolved.as_posix()
    drive = resolved.drive.rstrip(":").lower()
    return f"/{drive}{resolved.as_posix()[2:]}"


def _write_fake_command(directory: Path, name: str, source: str) -> None:
    path = directory / name
    path.write_text(
        f"#!/usr/bin/env bash\nset -Eeuo pipefail\n{source}",
        encoding="utf-8",
        newline="\n",
    )
    path.chmod(path.stat().st_mode | stat.S_IEXEC)


def _run_monitor_harness(
    tmp_path: Path,
    *,
    metrics_payload: dict[str, object],
    pretty_json: bool = False,
    live_payload: dict[str, object] | None = None,
    ready_payload: dict[str, object] | None = None,
    extra_env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    assert BASH_EXECUTABLE is not None
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()

    live_file = tmp_path / "live.json"
    ready_file = tmp_path / "ready.json"
    metrics_file = tmp_path / "metrics.json"
    indent = 2 if pretty_json else None
    live_file.write_text(
        json.dumps(live_payload or {"status": "alive"}, indent=indent),
        encoding="utf-8",
        newline="\n",
    )
    ready_file.write_text(
        json.dumps(ready_payload or {"status": "ready"}, indent=indent),
        encoding="utf-8",
        newline="\n",
    )
    metrics_file.write_text(
        json.dumps(metrics_payload, indent=indent),
        encoding="utf-8",
        newline="\n",
    )

    loadavg = tmp_path / "loadavg"
    loadavg.write_text("0.10 0.15 0.20 1/128 1234\n", encoding="utf-8", newline="\n")
    meminfo = tmp_path / "meminfo"
    meminfo.write_text(
        "MemTotal:        2000000 kB\n"
        "MemAvailable:    1500000 kB\n"
        "SwapTotal:       1000000 kB\n"
        "SwapFree:         950000 kB\n",
        encoding="utf-8",
        newline="\n",
    )
    nginx_log = tmp_path / "weiquan.access.log"
    nginx_log.write_text(
        '127.0.0.1 - - [24/Nov/2026:00:00:00 +0000] "GET / HTTP/1.1" 200 123 "-" "-"\n',
        encoding="utf-8",
        newline="\n",
    )
    backup_marker = tmp_path / "last-success.json"
    backup_marker.write_text(
        json.dumps(
            {
                "completed_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "status": "ok",
            },
            indent=indent,
        ),
        encoding="utf-8",
        newline="\n",
    )

    _write_fake_command(
        fake_bin,
        "curl",
        f"""
url="${{@: -1}}"
case "$url" in
    */live) cat "{_bash_path(live_file)}" ;;
    */ready) cat "{_bash_path(ready_file)}" ;;
    */internal/metrics) cat "{_bash_path(metrics_file)}" ;;
    *) exit 22 ;;
esac
""",
    )
    _write_fake_command(fake_bin, "docker", 'printf "running 0\\n"\n')
    _write_fake_command(fake_bin, "systemctl", "exit 0\n")
    _write_fake_command(
        fake_bin,
        "df",
        'printf "Filesystem 1024-blocks Used Available Capacity Mounted on\\n"\n'
        'printf "/dev/sda1 1000 350 650 35%% /\\n"\n',
    )

    env = os.environ.copy()
    env.update(
        {
            "APP_BASE_URL": "http://127.0.0.1:8001",
            "PROC_LOADAVG": _bash_path(loadavg),
            "PROC_MEMINFO": _bash_path(meminfo),
            "NGINX_ACCESS_LOG": _bash_path(nginx_log),
            "BACKUP_SUCCESS_MARKER": _bash_path(backup_marker),
            "PYTHON_BIN": _bash_path(Path(sys.executable)),
        }
    )
    if extra_env:
        env.update(extra_env)

    return subprocess.run(
        [
            BASH_EXECUTABLE,
            "-c",
            'export PATH="$1:/usr/bin:/bin:$PATH"; exec /bin/bash "$2"',
            "bash",
            _bash_path(fake_bin),
            _bash_path(SCRIPT),
        ],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def _base_metrics() -> dict[str, object]:
    return {
        "queue": {
            "ocr": {"name": "ocr", "running": 0, "waiting": 0, "max_concurrency": 1, "max_waiting": 2},
            "deepseek": {"name": "deepseek", "running": 0, "waiting": 0, "max_concurrency": 2, "max_waiting": 4},
        },
        "provider": {"name": "qwen", "status": "healthy", "sample_count": 5, "failure_count": 0, "last_result_at": None},
        "providers": {
            "qwen": {"name": "qwen", "status": "healthy", "sample_count": 5, "failure_count": 0, "last_result_at": None},
            "deepseek": {"name": "deepseek", "status": "healthy", "sample_count": 3, "failure_count": 0, "last_result_at": None},
        },
        "consult_stream": {"success": 12, "failure": 0, "rejected": 0, "last_result_at": None},
        "mail": {"success": 2, "failure": 0, "rejected": 0, "last_result_at": None},
        "captcha": {"success": 4, "failure": 0, "rejected": 1, "last_result_at": None},
        "attachment": {"available": True, "truncated": False, "files": 0, "bytes": 0, "oldest_age_seconds": 0},
    }


def test_monitor_covers_required_resource_and_service_signals() -> None:
    source = SCRIPT.read_text(encoding="utf-8")

    for marker in (
        "/proc/loadavg",
        "MemAvailable",
        "SwapFree",
        "DISK_MAX_USED_PERCENT",
        "RestartCount",
        "/live",
        "/ready",
        "/internal/metrics",
        "nginx",
        "5xx",
        "queue",
        "provider",
        "providers",
        "consult_stream",
        "mail",
        "captcha",
        "attachment",
        "last-success.json",
    ):
        assert marker in source
    assert "set -Eeuo pipefail" in source
    assert "set -x" not in source
    assert "-v load=" not in source
    assert "-v current_load=" in source
    assert "exit 1" in source
    assert 'grep -o "\\"${key}\\":{[^}]*}"' not in source


def test_monitoring_artifacts_use_strict_lf_line_endings() -> None:
    for path in (SCRIPT, MONITOR_SERVICE):
        assert b"\r" not in path.read_bytes(), f"CRLF detected in {path}"


def test_monitoring_units_are_bounded_non_overlapping_and_hook_alerting() -> None:
    service = MONITOR_SERVICE.read_text(encoding="utf-8")
    timer = (
        ROOT / "deploy" / "systemd" / "weiquan-monitor.timer"
    ).read_text(encoding="utf-8")

    assert "Type=oneshot" in service
    assert "TimeoutStartSec=" in service
    assert "flock" in service
    assert "OnFailure=" in service
    assert (
        "/usr/bin/bash "
        "/srv/weiquan/current/deploy/monitoring/check-services.sh"
        in service
    )
    assert "OnUnitActiveSec=5min" in timer
    assert "Persistent=true" in timer


@pytest.mark.skipif(BASH_EXECUTABLE is None, reason="bash unavailable")
def test_monitoring_shell_script_parses() -> None:
    assert BASH_EXECUTABLE is not None
    result = subprocess.run(
        [BASH_EXECUTABLE, "-n", _bash_path(SCRIPT)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr


@pytest.mark.skipif(BASH_EXECUTABLE is None, reason="bash unavailable")
def test_monitor_script_succeeds_on_pretty_nested_multi_provider_payload(
    tmp_path: Path,
) -> None:
    result = _run_monitor_harness(
        tmp_path,
        metrics_payload=_base_metrics(),
        pretty_json=True,
    )
    assert result.returncode == 0, result.stderr
    assert "monitor_succeeded" in result.stdout


@pytest.mark.skipif(BASH_EXECUTABLE is None, reason="bash unavailable")
def test_monitor_script_flags_consult_stream_failures(tmp_path: Path) -> None:
    metrics = _base_metrics()
    metrics["consult_stream"] = {
        "success": 2,
        "failure": 10,
        "rejected": 0,
        "last_result_at": None,
    }
    result = _run_monitor_harness(
        tmp_path,
        metrics_payload=metrics,
        pretty_json=True,
    )
    assert result.returncode == 1
    assert "consult_stream_failures" in result.stderr


@pytest.mark.skipif(BASH_EXECUTABLE is None, reason="bash unavailable")
def test_monitor_script_flags_qwen_degradation_even_when_deepseek_is_healthy(
    tmp_path: Path,
) -> None:
    metrics = _base_metrics()
    metrics["provider"] = {
        "name": "deepseek",
        "status": "healthy",
        "sample_count": 4,
        "failure_count": 0,
        "last_result_at": None,
    }
    metrics["providers"] = {
        "deepseek": {
            "name": "deepseek",
            "status": "healthy",
            "sample_count": 4,
            "failure_count": 0,
            "last_result_at": None,
        },
        "qwen": {
            "name": "qwen",
            "status": "degraded",
            "sample_count": 4,
            "failure_count": 3,
            "last_result_at": None,
        },
    }
    result = _run_monitor_harness(
        tmp_path,
        metrics_payload=metrics,
        pretty_json=True,
    )
    assert result.returncode == 1
    assert "provider_unhealthy" in result.stderr
    assert "provider_qwen_unhealthy" in result.stderr


@pytest.mark.skipif(BASH_EXECUTABLE is None, reason="bash unavailable")
def test_monitor_script_flags_zhipu_unavailable_in_providers_map(
    tmp_path: Path,
) -> None:
    metrics = _base_metrics()
    metrics["providers"] = {
        **metrics["providers"],  # type: ignore[dict-item]
        "zhipu": {
            "name": "zhipu",
            "status": "unavailable",
            "sample_count": 0,
            "failure_count": 0,
            "last_result_at": None,
        },
    }
    result = _run_monitor_harness(tmp_path, metrics_payload=metrics)
    assert result.returncode == 1
    assert "provider_unhealthy" in result.stderr
    assert "provider_zhipu_unhealthy" in result.stderr


@pytest.mark.skipif(BASH_EXECUTABLE is None, reason="bash unavailable")
def test_monitor_script_flags_distinct_qwen_flash_catalog_degradation(
    tmp_path: Path,
) -> None:
    metrics = _base_metrics()
    metrics["providers"] = {
        **metrics["providers"],  # type: ignore[dict-item]
        "qwen_flash": {
            "name": "qwen_flash",
            "status": "degraded",
            "sample_count": 3,
            "failure_count": 3,
            "last_result_at": None,
        },
    }
    result = _run_monitor_harness(
        tmp_path,
        metrics_payload=metrics,
        pretty_json=True,
    )
    assert result.returncode == 1
    assert "provider_unhealthy" in result.stderr
    assert "provider_qwen_flash_unhealthy" in result.stderr


def test_monitoring_runbook_has_thresholds_and_response_paths() -> None:
    source = (
        ROOT / "docs" / "runbooks" / "monitoring-and-alerts.md"
    ).read_text(encoding="utf-8")

    for marker in (
        "80%",
        "swap",
        "容器重启",
        "备份失败",
        "5xx",
        "Provider",
        "DirectMail",
        "CAPTCHA",
        "临时附件",
        "关闭新咨询",
    ):
        assert marker in source

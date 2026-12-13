from __future__ import annotations

import json
import logging
from logging.handlers import RotatingFileHandler
import os
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any


SAFE_LOG_FIELDS = frozenset(
    {
        "timestamp",
        "level",
        "event",
        "exception_type",
        "request_id",
        "identity_digest",
        "route",
        "method",
        "status_code",
        "duration_ms",
        "response_bytes",
        "category",
        "provider",
        "model",
        "input_tokens",
        "output_tokens",
        "total_tokens",
        "reservation_id",
        "quota_status",
        "ocr_pages",
        "max_output_tokens",
        "finish_reason",
        "content_status",
        "reasoning_tokens",
        "text_tokens",
        "attempt_index",
        "stream_mode",
        "billing_state",
        "received_bytes",
        "received_chars",
    }
)

_LOG_LEVELS = frozenset({"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"})
_EXCEPTION_TYPE_PATTERN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,99}$")
_LOG_MAX_BYTES = 20 * 1024 * 1024
_LOG_BACKUP_COUNT = 5

_EVENT_PATTERN = re.compile(r"^[a-z][a-z0-9_.-]{0,99}$")
_HEX_32_PATTERN = re.compile(r"^[0-9a-f]{32}$")
_HEX_64_PATTERN = re.compile(r"^[0-9a-f]{64}$")
_ROUTE_PATTERN = re.compile(r"^/[A-Za-z0-9_./{}:-]{0,255}$")
_METHOD_PATTERN = re.compile(r"^[A-Z]{1,12}$")
_SAFE_TOKEN_PATTERN = re.compile(r"^[A-Za-z0-9_.:-]{1,200}$")
_INTEGER_FIELDS = {
    "status_code",
    "duration_ms",
    "response_bytes",
    "input_tokens",
    "output_tokens",
    "total_tokens",
    "ocr_pages",
    "max_output_tokens",
    "reasoning_tokens",
    "text_tokens",
    "attempt_index",
    "received_bytes",
    "received_chars",
}
_PROVIDER_OPTIONAL_FIELDS = frozenset({'input_tokens', 'output_tokens', 'total_tokens',
    'max_output_tokens', 'reasoning_tokens', 'text_tokens', 'finish_reason'})


class SafeJsonFormatter(logging.Formatter):
    """Serialize only explicitly approved, non-content log metadata."""

    def format(self, record: logging.LogRecord) -> str:
        event = _safe_event(record)
        payload: dict[str, Any] = {
            "timestamp": _safe_timestamp(record),
            "level": _safe_level(record),
            "event": event,
        }
        exc_type_name = _safe_exception_type(record)
        if exc_type_name is not None:
            payload["exception_type"] = exc_type_name
        for field in SAFE_LOG_FIELDS - {
            "event",
            "timestamp",
            "level",
            "exception_type",
        }:
            value = _safe_value(field, record.__dict__.get(field))
            if value is not None or (event == 'provider.response' and field in _PROVIDER_OPTIONAL_FIELDS):
                payload[field] = value
        return json.dumps(
            payload,
            ensure_ascii=True,
            separators=(",", ":"),
            sort_keys=True,
        )


def configure_safe_json_logging(
    log_dir: Path,
    *,
    filename: str = "app.jsonl",
    max_bytes: int = _LOG_MAX_BYTES,
    backup_count: int = _LOG_BACKUP_COUNT,
) -> logging.Logger:
    directory = Path(log_dir).resolve()
    normalized_filename = filename.strip()
    if (
        not normalized_filename
        or Path(normalized_filename).name != normalized_filename
        or not normalized_filename.endswith(".jsonl")
    ):
        raise ValueError("日志文件名无效")
    directory.mkdir(parents=True, exist_ok=True)
    try:
        directory.chmod(0o700)
    except OSError:
        pass

    target = directory / normalized_filename
    logger = logging.getLogger("weiquan")
    logger.setLevel(logging.INFO)
    logger.propagate = False
    resolved_target = os.path.normcase(str(target))
    for handler in logger.handlers:
        if (
            isinstance(handler, logging.FileHandler)
            and os.path.normcase(handler.baseFilename) == resolved_target
        ):
            return logging.getLogger("weiquan.request")

    handler = RotatingFileHandler(
        target,
        maxBytes=max_bytes,
        backupCount=backup_count,
        encoding="utf-8",
        delay=True,
    )
    handler.setFormatter(SafeJsonFormatter())
    logger.addHandler(handler)
    return logging.getLogger("weiquan.request")


def _safe_timestamp(record: logging.LogRecord) -> str:
    return (
        datetime.fromtimestamp(record.created, tz=UTC)
        .isoformat()
        .replace("+00:00", "Z")
    )


def _safe_level(record: logging.LogRecord) -> str:
    level = str(getattr(record, "levelname", "")).upper()
    return level if level in _LOG_LEVELS else "INFO"


def _safe_exception_type(record: logging.LogRecord) -> str | None:
    exc_info = record.exc_info
    candidate: object = None
    if isinstance(exc_info, tuple) and exc_info and exc_info[0] is not None:
        exc_cls = exc_info[0]
        if isinstance(exc_cls, type):
            candidate = exc_cls.__name__
    if candidate is None:
        candidate = record.__dict__.get("exception_type")
    if isinstance(candidate, str) and _EXCEPTION_TYPE_PATTERN.fullmatch(
        candidate
    ):
        return candidate
    return None


def _safe_event(record: logging.LogRecord) -> str:
    if (
        isinstance(record.msg, str)
        and not record.args
        and _EVENT_PATTERN.fullmatch(record.msg)
    ):
        return record.msg
    return "application.event"


def _safe_value(field: str, value: object) -> object | None:
    if value is None:
        return None
    if field in _INTEGER_FIELDS:
        if isinstance(value, bool):
            return None
        try:
            normalized = int(value)
        except (TypeError, ValueError, OverflowError):
            return None
        return normalized if normalized >= 0 else None
    if not isinstance(value, str):
        return None
    if field == "request_id":
        return value if _HEX_32_PATTERN.fullmatch(value) else None
    if field == "identity_digest":
        return value if _HEX_64_PATTERN.fullmatch(value) else None
    if field == "route":
        return value if _ROUTE_PATTERN.fullmatch(value) else None
    if field == "method":
        return value if _METHOD_PATTERN.fullmatch(value) else None
    if field == 'finish_reason':
        return value if value in {'stop', 'length', 'content_filter', 'tool_calls', 'function_call'} else None
    if field == 'content_status':
        return value if value in {'empty', 'nonempty', 'missing', 'invalid'} else None
    if field == "billing_state":
        return value if value in {"not_sent", "metered", "cost_unknown"} else None
    if field == "stream_mode":
        return value if value in {"sse", "json"} else None
    if field in {"category", "provider", "model", "quota_status"}:
        return value if _SAFE_TOKEN_PATTERN.fullmatch(value) else None
    if field == "reservation_id":
        return value if _SAFE_TOKEN_PATTERN.fullmatch(value) else None
    return None

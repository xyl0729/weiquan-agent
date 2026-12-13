from __future__ import annotations

import io
import json
import logging
import re
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.observability.logging import (
    SAFE_LOG_FIELDS,
    SafeJsonFormatter,
    configure_safe_json_logging,
)
from app.observability.request_context import (
    RequestContextMiddleware,
    identity_log_digest,
    set_request_identity,
)


SECRET_MARKER = "SENSITIVE-LOG-MARKER-9f4a"


@pytest.mark.parametrize('content,reason,details,status', [
    ('', 'length', {'reasoning_tokens':32}, 'empty'),
    ('{"ok":true}', 'stop', {'reasoning_tokens':0, 'text_tokens':8}, 'nonempty'),
    (None, 'content_filter', {}, 'missing'),
    ('{"ok":true}', SECRET_MARKER, {'reasoning_tokens':SECRET_MARKER}, 'nonempty'),
])
def test_provider_response_log_records_termination_without_content(tmp_path, content, reason, details, status):
    from app.agent.errors import ProviderOutputError
    from app.providers.qwen import QwenProvider
    logger = configure_safe_json_logging(tmp_path, filename='provider.jsonl')
    application = FastAPI()
    application.add_middleware(RequestContextMiddleware, identity_secret=b'logging-test-secret-at-least-16', logger=logger)
    calls = []
    def upstream(request):
        calls.append(request)
        return httpx.Response(200,json={'id':SECRET_MARKER,
            'choices':[{'finish_reason':reason,'message':{'content':content,'reasoning_content':SECRET_MARKER}}],
            'usage':{'prompt_tokens':12,'completion_tokens':32,'total_tokens':44,'completion_tokens_details':details}})
    @application.post('/probe')
    async def probe():
        async with httpx.AsyncClient(transport=httpx.MockTransport(upstream)) as client:
            provider = QwenProvider(api_key='test-credential',model='kimi-k3.1-pro',client=client,
                base_url='https://maas.qianwenaiapi.com/compatible-mode/v1')
            try:
                await provider._request({'model':provider.model,'max_tokens':64,'messages':[{'role':'user','content':SECRET_MARKER}]})
            except ProviderOutputError:
                return {'usable':False}
        return {'usable':True}
    response = TestClient(application).post('/probe')
    for handler in logging.getLogger('weiquan').handlers:
        handler.flush()
    encoded = (tmp_path/'provider.jsonl').read_text(encoding='utf8')
    events = [json.loads(line) for line in encoded.splitlines()]
    records = [row for row in events if row['event']=='provider.response']
    assert len(records)==1 and len(calls)==1
    record = records[0]
    assert record['request_id']==response.headers['x-request-id']
    assert record['max_output_tokens']==64
    assert record['content_status']==status
    assert record['finish_reason']==(None if reason==SECRET_MARKER else reason)
    assert record['reasoning_tokens']==(None if reason==SECRET_MARKER else details.get('reasoning_tokens'))
    assert record['text_tokens']==details.get('text_tokens')
    assert record['input_tokens']==12 and record['output_tokens']==32 and record['total_tokens']==44
    assert SECRET_MARKER not in encoded and 'test-credential' not in encoded
    assert 'reasoning_content' not in encoded and '{"ok":true}' not in encoded


@pytest.mark.parametrize('body', ['{"choices":[{"message":{"content":"ok"}}]}', 'not JSON', '[]'])
def test_missing_response_metrics_remain_unknown_instead_of_zero(body, caplog):
    from app.agent.errors import ProviderOutputError
    from app.providers.deepseek import DeepSeekProvider
    with caplog.at_level(logging.INFO, logger='weiquan.provider'):
        provider = DeepSeekProvider(api_key='fixture')
        try:
            provider._parse_response(httpx.Response(200,content=body))
        except ProviderOutputError:
            pass
    record = next(r for r in caplog.records if r.msg=='provider.response')
    event = json.loads(SafeJsonFormatter().format(record))
    for field in ('input_tokens','output_tokens','total_tokens','reasoning_tokens','text_tokens','finish_reason','max_output_tokens'):
        assert field in event and event[field] is None


def test_normal_local_application_enables_private_diagnostic_log(tmp_path):
    from app.main import create_app
    from tests.test_pipeline import make_pipeline
    pipeline, _ = make_pipeline(tmp_path)
    pipeline.settings = pipeline.settings.model_copy(update={'log_dir':tmp_path/'logs'})
    with TestClient(create_app(pipeline.settings, pipeline=pipeline)) as client:
        response = client.get('/api/providers')
        assert response.status_code == 200
    log = tmp_path/'logs/app.jsonl'
    assert log.is_file()
    records = [json.loads(line) for line in log.read_text(encoding='utf8').splitlines()]
    assert any(row.get('request_id') == response.headers['x-request-id'] for row in records)


def test_stream_error_log_matches_browser_request_id(tmp_path):
    from app.api.streaming import consult_event_stream
    from app.agent.errors import ProviderError
    logger = configure_safe_json_logging(tmp_path, filename='stream.jsonl')
    application = FastAPI()
    application.add_middleware(RequestContextMiddleware, identity_secret=b'logging-test-secret-at-least-16', logger=logger)
    @application.post('/stream')
    async def stream():
        async def run(progress):
            raise ProviderError('provider_network')
        return consult_event_stream(run)
    response = TestClient(application).post('/stream')
    for handler in logging.getLogger('weiquan').handlers:
        handler.flush()
    events = [json.loads(line) for line in (tmp_path/'stream.jsonl').read_text(encoding='utf8').splitlines()]
    error = next(row for row in events if row['event']=='consult_stream.error')
    assert error.get('request_id')==response.headers['x-request-id']
    assert error['category']=='provider_network'


def _logger(stream: io.StringIO) -> logging.Logger:
    logger = logging.getLogger(f"test.safe.{id(stream)}")
    logger.handlers.clear()
    logger.propagate = False
    logger.setLevel(logging.INFO)
    handler = logging.StreamHandler(stream)
    handler.setFormatter(SafeJsonFormatter())
    logger.addHandler(handler)
    return logger


def test_json_formatter_emits_only_the_explicit_allowlist() -> None:
    stream = io.StringIO()
    logger = _logger(stream)

    logger.info(
        "consult.completed",
        extra={
            "request_id": "a" * 32,
            "identity_digest": "b" * 64,
            "route": "/api/consult",
            "method": "POST",
            "status_code": 200,
            "duration_ms": 17,
            "category": "ok",
            "password": SECRET_MARKER,
            "authorization": f"Bearer {SECRET_MARKER}",
            "cookie": SECRET_MARKER,
            "message_body": SECRET_MARKER,
            "model_output": SECRET_MARKER,
            "uploaded_filename": SECRET_MARKER,
            "ocr_text": SECRET_MARKER,
            "path": SECRET_MARKER,
            "secret": SECRET_MARKER,
        },
    )

    encoded = stream.getvalue()
    payload = json.loads(encoded)
    assert set(payload) <= SAFE_LOG_FIELDS
    assert payload["event"] == "consult.completed"
    assert payload["request_id"] == "a" * 32
    assert payload["status_code"] == 200
    assert SECRET_MARKER not in encoded
    assert "authorization" not in encoded.casefold()
    assert "cookie" not in encoded.casefold()


def test_formatter_replaces_unstructured_messages_and_exceptions() -> None:
    stream = io.StringIO()
    logger = _logger(stream)

    try:
        raise RuntimeError(SECRET_MARKER)
    except RuntimeError:
        logger.exception(f"free-form {SECRET_MARKER}")

    encoded = stream.getvalue()
    payload = json.loads(encoded)
    assert payload["event"] == "application.event"
    assert SECRET_MARKER not in encoded
    assert "traceback" not in encoded.casefold()


def test_request_context_ignores_supplied_ids_and_hashes_identity() -> None:
    stream = io.StringIO()
    logger = _logger(stream)
    secret = b"request-log-identity-secret-value-32"
    application = FastAPI()
    application.add_middleware(
        RequestContextMiddleware,
        identity_secret=secret,
        logger=logger,
    )

    @application.get("/probe")
    def probe() -> dict[str, bool]:
        set_request_identity("user", "user-id-do-not-log")
        return {"ok": True}

    supplied = "attacker-controlled-request-id"
    response = TestClient(application).get(
        "/probe",
        headers={
            "X-Request-ID": supplied,
            "Authorization": f"Bearer {SECRET_MARKER}",
            "Cookie": f"session={SECRET_MARKER}",
        },
    )

    request_id = response.headers["x-request-id"]
    payload = json.loads(stream.getvalue())
    assert response.status_code == 200
    assert re.fullmatch(r"[0-9a-f]{32}", request_id)
    assert request_id != supplied
    assert payload["request_id"] == request_id
    assert payload["identity_digest"] == identity_log_digest(
        "user",
        "user-id-do-not-log",
        secret,
    )
    assert "user-id-do-not-log" not in stream.getvalue()
    assert SECRET_MARKER not in stream.getvalue()


def test_identity_digest_is_scoped_and_requires_an_independent_secret() -> None:
    secret = b"request-log-identity-secret-value-32"
    user = identity_log_digest("user", "same-id", secret)
    trial = identity_log_digest("trial", "same-id", secret)

    assert re.fullmatch(r"[0-9a-f]{64}", user)
    assert user != trial
    assert user != identity_log_digest(
        "user",
        "same-id",
        b"another-request-log-secret-value-32",
    )


def test_production_logger_writes_only_safe_json(
    tmp_path: Path,
) -> None:
    logger = configure_safe_json_logging(
        tmp_path,
        filename="test-app.jsonl",
    )
    logger.info(
        "request.completed",
        extra={
            "request_id": "c" * 32,
            "status_code": 200,
            "password": SECRET_MARKER,
        },
    )
    for handler in logging.getLogger("weiquan").handlers:
        handler.flush()

    encoded = (tmp_path / "test-app.jsonl").read_text(
        encoding="utf-8"
    )
    assert json.loads(encoded)["request_id"] == "c" * 32
    assert SECRET_MARKER not in encoded

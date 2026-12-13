from __future__ import annotations

import hashlib
import hmac

import pytest
from starlette.requests import Request

from app.security.network import (
    client_ip_from_request,
    hmac_ip_digest,
    normalize_ip_address,
)


def _request(
    *,
    peer: str,
    headers: dict[str, str] | None = None,
) -> Request:
    raw_headers = [
        (name.lower().encode("ascii"), value.encode("ascii"))
        for name, value in (headers or {}).items()
    ]
    return Request(
        {
            "type": "http",
            "method": "GET",
            "path": "/",
            "headers": raw_headers,
            "client": (peer, 12345),
            "scheme": "https",
            "server": ("app", 8001),
        }
    )


def test_ip_normalization_collapses_equivalent_addresses() -> None:
    assert normalize_ip_address(" 203.0.113.9 ") == "203.0.113.9"
    assert normalize_ip_address("::ffff:203.0.113.9") == "203.0.113.9"
    assert normalize_ip_address("2001:0db8:0:0::1") == "2001:db8::1"

    with pytest.raises(ValueError):
        normalize_ip_address("not-an-ip")


def test_proxy_headers_are_only_trusted_from_loopback() -> None:
    forged = _request(
        peer="198.51.100.7",
        headers={
            "X-Real-IP": "203.0.113.8",
            "X-Forwarded-For": "203.0.113.9",
        },
    )
    proxied = _request(
        peer="127.0.0.1",
        headers={
            "X-Real-IP": "203.0.113.8",
            "X-Forwarded-For": "198.51.100.2, 203.0.113.9",
        },
    )
    real_ip_only = _request(
        peer="127.0.0.1",
        headers={
            "X-Real-IP": "203.0.113.8",
        },
    )
    forwarded_only = _request(
        peer="::1",
        headers={
            "X-Forwarded-For": "198.51.100.2, 203.0.113.9",
        },
    )
    malformed_real_ip_with_xff = _request(
        peer="127.0.0.1",
        headers={
            "X-Real-IP": "not-an-ip",
            "X-Forwarded-For": "198.51.100.2, 203.0.113.9",
        },
    )

    assert client_ip_from_request(forged) == "198.51.100.7"
    assert client_ip_from_request(proxied) == "203.0.113.9"
    assert client_ip_from_request(real_ip_only) == "203.0.113.8"
    assert client_ip_from_request(forwarded_only) == "203.0.113.9"
    assert client_ip_from_request(malformed_real_ip_with_xff) == "203.0.113.9"


def test_trusted_proxy_cidrs_extract_right_to_left_across_non_loopback_hops() -> None:
    trusted = "127.0.0.0/8,::1/128,172.16.0.0/12,10.0.0.0/8"
    multi_hop = _request(
        peer="172.18.0.2",
        headers={
            "X-Real-IP": "198.51.100.99",
            "X-Forwarded-For": "1.2.3.4, 203.0.113.50, 10.0.0.5",
        },
    )
    untrusted_docker_without_config = _request(
        peer="172.18.0.2",
        headers={
            "X-Forwarded-For": "203.0.113.50",
        },
    )
    empty_trusted = _request(
        peer="127.0.0.1",
        headers={
            "X-Forwarded-For": "203.0.113.50",
            "X-Real-IP": "203.0.113.51",
        },
    )

    assert client_ip_from_request(multi_hop, trusted_proxies=trusted) == "203.0.113.50"
    assert client_ip_from_request(untrusted_docker_without_config) == "172.18.0.2"
    assert client_ip_from_request(empty_trusted, trusted_proxies="") == "127.0.0.1"


def test_trusted_proxy_cidrs_read_from_app_settings() -> None:
    from types import SimpleNamespace
    from app.config import Settings

    settings = Settings(
        _env_file=None,
        trusted_proxy_cidrs="127.0.0.0/8,::1/128,172.16.0.0/12",
    )
    request = Request(
        {
            "type": "http",
            "method": "GET",
            "path": "/",
            "headers": [
                (b"x-forwarded-for", b"198.51.100.1, 203.0.113.42"),
            ],
            "client": ("172.18.0.10", 12345),
            "scheme": "https",
            "server": ("app", 8001),
            "app": SimpleNamespace(state=SimpleNamespace(settings=settings)),
        }
    )

    assert client_ip_from_request(request) == "203.0.113.42"


def test_invalid_loopback_proxy_header_falls_back_to_peer() -> None:
    request = _request(
        peer="127.0.0.1",
        headers={"X-Real-IP": "invalid"},
    )

    assert client_ip_from_request(request) == "127.0.0.1"


def test_ip_digest_uses_domain_separated_hmac() -> None:
    secret = b"i" * 32
    digest = hmac_ip_digest("::ffff:203.0.113.9", secret)
    expected = hmac.new(
        secret,
        b"weiquan-trial-ip-v1:203.0.113.9",
        hashlib.sha256,
    ).hexdigest()

    assert digest == expected
    assert "203.0.113.9" not in digest
    assert len(digest) == 64


from __future__ import annotations

import hashlib
import hmac
import ipaddress
from collections.abc import Sequence

from starlette.requests import Request


IPNetwork = ipaddress.IPv4Network | ipaddress.IPv6Network
DEFAULT_TRUSTED_PROXY_CIDRS = "127.0.0.0/8,::1/128"
DEFAULT_TRUSTED_PROXY_NETWORKS: tuple[IPNetwork, ...] = (
    ipaddress.ip_network("127.0.0.0/8"),
    ipaddress.ip_network("::1/128"),
)


def normalize_ip_address(value: str) -> str:
    address = ipaddress.ip_address(value.strip())
    if isinstance(address, ipaddress.IPv6Address):
        mapped = address.ipv4_mapped
        if mapped is not None:
            return str(mapped)
    return address.compressed


def parse_trusted_proxy_cidrs(
    value: str | Sequence[str | IPNetwork],
) -> tuple[IPNetwork, ...]:
    items = value.split(",") if isinstance(value, str) else value
    networks: list[IPNetwork] = []
    for item in items:
        if isinstance(item, (ipaddress.IPv4Network, ipaddress.IPv6Network)):
            network: IPNetwork = item
        else:
            raw = item.strip()
            if not raw:
                continue
            network = ipaddress.ip_network(raw, strict=False)
        if network not in networks:
            networks.append(network)
    return tuple(networks)


def _is_trusted_proxy(
    ip_value: str,
    networks: Sequence[IPNetwork],
) -> bool:
    if not networks:
        return False
    address = ipaddress.ip_address(ip_value)
    return any(
        address.version == network.version and address in network
        for network in networks
    )


def _trusted_networks_for_request(
    request: Request,
    trusted_proxies: str | Sequence[str | IPNetwork] | None,
) -> tuple[IPNetwork, ...]:
    if trusted_proxies is not None:
        return parse_trusted_proxy_cidrs(trusted_proxies)
    app = request.scope.get("app")
    state = getattr(app, "state", None)
    settings = getattr(state, "settings", None)
    configured = getattr(settings, "trusted_proxy_networks", None)
    if configured is not None:
        return tuple(configured)
    return DEFAULT_TRUSTED_PROXY_NETWORKS


def client_ip_from_request(
    request: Request,
    *,
    trusted_proxies: str | Sequence[str | IPNetwork] | None = None,
) -> str:
    peer_value = request.client.host if request.client else "0.0.0.0"
    try:
        peer = normalize_ip_address(peer_value)
    except ValueError:
        return "0.0.0.0"

    networks = _trusted_networks_for_request(request, trusted_proxies)
    if not _is_trusted_proxy(peer, networks):
        return peer

    forwarded_headers = request.headers.getlist("x-forwarded-for")
    if forwarded_headers:
        raw_hops = [
            hop.strip()
            for header in forwarded_headers
            for hop in header.split(",")
        ]
        last_valid_trusted: str | None = None
        for raw_hop in reversed(raw_hops):
            try:
                candidate = normalize_ip_address(raw_hop)
            except ValueError:
                break
            if not _is_trusted_proxy(candidate, networks):
                return candidate
            last_valid_trusted = candidate
        if last_valid_trusted is not None:
            return last_valid_trusted

    real_ip = request.headers.get("x-real-ip")
    if real_ip is not None:
        try:
            return normalize_ip_address(real_ip)
        except ValueError:
            return peer
    return peer


extract_client_ip = client_ip_from_request


def hmac_ip_digest(ip_address: str, secret: bytes) -> str:
    if len(secret) < 32:
        raise ValueError("IP HMAC 密钥至少需要 32 字节")
    normalized = normalize_ip_address(ip_address)
    payload = f"weiquan-trial-ip-v1:{normalized}".encode("ascii")
    return hmac.new(secret, payload, hashlib.sha256).hexdigest()


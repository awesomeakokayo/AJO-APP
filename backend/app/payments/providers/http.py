"""Shared provider HTTP helpers: timeouts, transport-error mapping.

Provider network failures (timeout, DNS, connection refused, HTTP 5xx) map to
ProviderUnavailable — the payment service decides whether that means
`unknown` (never `failed` without verification). No secrets are ever logged.
"""

import httpx

from app.core.config import settings
from app.payments.exceptions import ProviderUnavailable


def provider_client(timeout: float | None = None) -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=timeout or settings.payment_verify_timeout_seconds)


def map_http_error(exc: httpx.HTTPError, provider: str) -> None:
    """Convert transport-level httpx failures into ProviderUnavailable."""
    raise ProviderUnavailable(
        detail=f"Payment provider '{provider}' request failed: {type(exc).__name__}"
    ) from exc


async def post_json(
    client: httpx.AsyncClient,
    provider: str,
    url: str,
    *,
    headers: dict[str, str] | None = None,
    json: dict | None = None,
) -> dict:
    """POST JSON with uniform timeout/transport handling. Returns parsed body."""
    try:
        resp = await client.post(url, headers=headers, json=json)
        resp.raise_for_status()
        return resp.json()
    except httpx.TimeoutException as exc:
        map_http_error(exc, provider)
    except httpx.HTTPError as exc:
        map_http_error(exc, provider)
    raise ProviderUnavailable(detail=f"Payment provider '{provider}' returned an empty response")


async def get_json(
    client: httpx.AsyncClient,
    provider: str,
    url: str,
    *,
    headers: dict[str, str] | None = None,
) -> dict:
    """GET JSON with uniform timeout/transport handling. Returns parsed body."""
    try:
        resp = await client.get(url, headers=headers)
        resp.raise_for_status()
        return resp.json()
    except httpx.TimeoutException as exc:
        map_http_error(exc, provider)
    except httpx.HTTPError as exc:
        map_http_error(exc, provider)
    raise ProviderUnavailable(detail=f"Payment provider '{provider}' returned an empty response")

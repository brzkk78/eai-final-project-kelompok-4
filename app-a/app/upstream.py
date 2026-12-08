"""Klien REST A -> B dengan timeout, validasi status HTTP, dan penanganan error."""

import httpx

from .config import Settings


class UpstreamError(RuntimeError):
    pass


class UpstreamTimeout(UpstreamError):
    pass


class UpstreamUnavailable(UpstreamError):
    pass


class UpstreamProtocolError(UpstreamError):
    pass


async def fetch_sessions(settings: Settings, transport: httpx.AsyncBaseTransport | None = None):
    """GET /v1/sessions pada B. Browser tidak pernah memanggil endpoint ini langsung."""
    timeout = httpx.Timeout(settings.rest_timeout)
    async with httpx.AsyncClient(timeout=timeout, transport=transport) as client:
        try:
            response = await client.get(
                f"{settings.b_base_url.rstrip('/')}/v1/sessions",
                headers={"X-Service-Token": settings.service_token},
            )
        except httpx.TimeoutException as exc:
            raise UpstreamTimeout("Backend B tidak merespons dalam batas waktu") from exc
        except httpx.HTTPError as exc:
            raise UpstreamUnavailable(f"Backend B tidak dapat dihubungi: {exc}") from exc

    if response.status_code != 200:
        raise UpstreamUnavailable(f"Backend B mengembalikan HTTP {response.status_code}")
    try:
        body = response.json()
    except ValueError as exc:
        raise UpstreamProtocolError("Respons katalog B bukan JSON valid") from exc
    if not isinstance(body, dict) or not isinstance(body.get("items"), list):
        raise UpstreamProtocolError("Format katalog B tidak sesuai kontrak")
    return body["items"]

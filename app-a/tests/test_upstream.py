import httpx
import pytest

from app import upstream
from app.config import Settings

SETTINGS = Settings(b_base_url="http://b.test", rest_timeout=1.0)


async def test_fetch_sessions_success():
    transport = httpx.MockTransport(
        lambda request: httpx.Response(200, json={"items": [{"id": "s1", "title": "Sesi 1"}]})
    )
    items = await upstream.fetch_sessions(SETTINGS, transport=transport)
    assert items == [{"id": "s1", "title": "Sesi 1"}]


async def test_fetch_sessions_maps_upstream_5xx():
    transport = httpx.MockTransport(lambda request: httpx.Response(503, json={"detail": "down"}))
    with pytest.raises(upstream.UpstreamUnavailable):
        await upstream.fetch_sessions(SETTINGS, transport=transport)


async def test_fetch_sessions_maps_timeout():
    def handler(request):
        raise httpx.ReadTimeout("timeout", request=request)

    transport = httpx.MockTransport(handler)
    with pytest.raises(upstream.UpstreamTimeout):
        await upstream.fetch_sessions(SETTINGS, transport=transport)


async def test_fetch_sessions_rejects_bad_contract():
    transport = httpx.MockTransport(
        lambda request: httpx.Response(200, json={"items": "bukan-list"})
    )
    with pytest.raises(upstream.UpstreamProtocolError):
        await upstream.fetch_sessions(SETTINGS, transport=transport)

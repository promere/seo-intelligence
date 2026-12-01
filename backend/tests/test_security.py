import pytest
from httpx import ASGITransport, AsyncClient
from app.main import app


@pytest.mark.asyncio
async def test_get_requests_bypass_csrf_protection():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        response = await client.get("/healthz/live")
        assert response.status_code == 200
        assert response.json() == {"status": "ok"}


@pytest.mark.asyncio
async def test_post_without_x_requested_with_rejected():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        response = await client.post(
            "/api/v1/projects",
            json={"name": "Test", "primary_domain": "example.com", "gsc_property_id": "sc-domain:example.com", "gsc_property_type": "domain"},
            headers={"Origin": "http://localhost:3000"},
        )
        assert response.status_code == 403
        assert "X-Requested-With" in response.json()["detail"]


@pytest.mark.asyncio
async def test_post_with_untrusted_origin_rejected():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        response = await client.post(
            "/api/v1/projects",
            json={"name": "Test", "primary_domain": "example.com", "gsc_property_id": "sc-domain:example.com", "gsc_property_type": "domain"},
            headers={
                "Origin": "http://untrusted.example",
                "X-Requested-With": "XMLHttpRequest",
            },
        )
        assert response.status_code == 403
        assert "Origin" in response.json()["detail"]

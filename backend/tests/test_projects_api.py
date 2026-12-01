import uuid
import pytest
from httpx import AsyncClient
from app.models.project import Project


@pytest.mark.asyncio
async def test_list_projects(client: AsyncClient, sample_project: Project):
    response = await client.get("/api/v1/projects")
    assert response.status_code == 200
    data = response.json()
    assert data["total"] >= 1
    assert any(p["id"] == str(sample_project.id) for p in data["items"])


@pytest.mark.asyncio
async def test_create_project(client: AsyncClient):
    payload = {
        "name": "New Project",
        "primary_domain": "example.org",
        "gsc_property_id": "https://example.org/",
        "gsc_property_type": "url-prefix",
        "platform": "shopify",
        "timezone": "Europe/Istanbul",
        "status": "active",
        "settings": {"ecommerce": True},
    }
    response = await client.post("/api/v1/projects", json=payload)
    assert response.status_code == 201
    data = response.json()
    assert data["name"] == "New Project"
    assert data["primary_domain"] == "example.org"
    assert data["gsc_property_id"] == "https://example.org/"
    assert data["has_credentials"] is False


@pytest.mark.asyncio
async def test_create_duplicate_project_fails(client: AsyncClient, sample_project: Project):
    payload = {
        "name": "Duplicate Project",
        "primary_domain": "example.com",
        "gsc_property_id": sample_project.gsc_property_id,
        "gsc_property_type": "domain",
    }
    response = await client.post("/api/v1/projects", json=payload)
    assert response.status_code == 400
    assert "already exists" in response.json()["detail"]


@pytest.mark.asyncio
async def test_get_project_by_id(client: AsyncClient, sample_project: Project):
    response = await client.get(f"/api/v1/projects/{sample_project.id}")
    assert response.status_code == 200
    data = response.json()
    assert data["id"] == str(sample_project.id)
    assert data["name"] == sample_project.name


@pytest.mark.asyncio
async def test_get_project_not_found(client: AsyncClient):
    random_id = uuid.uuid4()
    response = await client.get(f"/api/v1/projects/{random_id}")
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_update_project(client: AsyncClient, sample_project: Project):
    update_payload = {"name": "Updated Name", "platform": "custom"}
    response = await client.put(f"/api/v1/projects/{sample_project.id}", json=update_payload)
    assert response.status_code == 200
    data = response.json()
    assert data["name"] == "Updated Name"


@pytest.mark.asyncio
async def test_delete_project(client: AsyncClient, sample_project: Project):
    response = await client.delete(f"/api/v1/projects/{sample_project.id}")
    assert response.status_code == 200
    assert response.json() == {"deleted": True}

    # Verify deleted
    get_res = await client.get(f"/api/v1/projects/{sample_project.id}")
    assert get_res.status_code == 404

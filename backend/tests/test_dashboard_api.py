from datetime import date
import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.project import Project
from app.repositories.gsc_repo import GSCRepository


@pytest.mark.asyncio
async def test_dashboard_endpoint_empty(client: AsyncClient, sample_project: Project):
    response = await client.get(
        f"/api/v1/projects/{sample_project.id}/dashboard?start=2025-01-01&end=2025-01-07"
    )
    assert response.status_code == 200
    data = response.json()
    assert data["has_data"] is False
    assert "disclaimer" in data
    assert "Google Search Console" in data["disclaimer"] or "Pacific Time" in data["disclaimer"]
    assert data["kpis"]["period"]["clicks"] is None
    assert data["kpis"]["period"]["impressions"] is None


@pytest.mark.asyncio
async def test_keywords_api_and_export_sanitization(
    client: AsyncClient, sample_project: Project, db_session: AsyncSession
):
    target_date = date(2025, 1, 5)
    # Insert keyword that looks like a spreadsheet formula to test CSV formula injection sanitization
    dangerous_query = "=cmd|' /C calc'!A0"
    normal_query = "seo optimization"

    await GSCRepository.insert_partition_rows(
        session=db_session,
        project_id=sample_project.id,
        dataset_type="keyword",
        search_type="web",
        target_date=target_date,
        rows=[
            {"query": dangerous_query, "clicks": 5, "impressions": 50, "ctr": 0.1, "position": 3.0},
            {"query": normal_query, "clicks": 20, "impressions": 200, "ctr": 0.1, "position": 1.5},
        ],
    )
    await db_session.commit()

    # Query keywords endpoint
    kw_res = await client.get(
        f"/api/v1/projects/{sample_project.id}/keywords?start=2025-01-01&end=2025-01-10"
    )
    assert kw_res.status_code == 200
    kw_data = kw_res.json()
    assert kw_data["total"] == 2

    # Query keywords distribution
    dist_res = await client.get(
        f"/api/v1/projects/{sample_project.id}/keywords/distribution?start=2025-01-01&end=2025-01-10"
    )
    assert dist_res.status_code == 200
    dist_data = dist_res.json()
    assert "buckets" in dist_data
    assert dist_data["buckets"]["1-3"] == 2

    # Query CSV export
    export_res = await client.get(
        f"/api/v1/projects/{sample_project.id}/keywords/export?start=2025-01-01&end=2025-01-10"
    )
    assert export_res.status_code == 200
    csv_text = export_res.text
    # Verify formula injection sanitization: dangerous formula MUST be prepended with a tab (\t)
    assert f"\t{dangerous_query}" in csv_text
    assert "Query,Clicks,Impressions" in csv_text


@pytest.mark.asyncio
async def test_pages_api_and_export(
    client: AsyncClient, sample_project: Project, db_session: AsyncSession
):
    target_date = date(2025, 1, 5)
    page_url = "https://example.com/blog/seo-guide"

    await GSCRepository.insert_partition_rows(
        session=db_session,
        project_id=sample_project.id,
        dataset_type="page",
        search_type="web",
        target_date=target_date,
        rows=[{"page": page_url, "clicks": 15, "impressions": 150, "ctr": 0.1, "position": 2.2}],
    )
    await db_session.commit()

    pages_res = await client.get(
        f"/api/v1/projects/{sample_project.id}/pages?start=2025-01-01&end=2025-01-10"
    )
    assert pages_res.status_code == 200
    pages_data = pages_res.json()
    assert pages_data["total"] == 1
    assert pages_data["items"][0]["page"] == page_url

    # Export
    export_res = await client.get(
        f"/api/v1/projects/{sample_project.id}/pages/export?start=2025-01-01&end=2025-01-10"
    )
    assert export_res.status_code == 200
    assert page_url in export_res.text

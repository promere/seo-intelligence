import csv
import io
import uuid
from datetime import datetime
from typing import Literal, Optional
from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.analytics.dashboard import get_position_distribution
from app.core.database import get_db
from app.repositories.gsc_repo import GSCRepository
from app.repositories.project_repo import ProjectRepository
from app.schemas.keywords import KeywordDistributionResponse, KeywordRow
from app.schemas.project import PaginatedResponse

router = APIRouter(prefix="/projects/{project_id}/keywords", tags=["keywords"])


def _sanitize_csv_cell(value: Optional[object]) -> str:
    """Sanitize cell contents to prevent CSV / spreadsheet formula injection."""
    if value is None:
        return ""
    val_str = str(value)
    if val_str and val_str[0] in ("=", "+", "-", "@"):
        return "\t" + val_str
    return val_str


@router.get("", response_model=PaginatedResponse[KeywordRow])
async def get_keywords(
    project_id: uuid.UUID,
    start: str = Query(..., description="Start date (YYYY-MM-DD)"),
    end: str = Query(..., description="End date (YYYY-MM-DD)"),
    page: int = Query(1, ge=1, description="Page number"),
    page_size: int = Query(50, ge=1, le=500, description="Page size"),
    sort_by: Literal["impressions", "clicks", "ctr", "position", "query"] = Query(
        "impressions", description="Sort column"
    ),
    sort_dir: Literal["asc", "desc"] = Query("desc", description="Sort direction"),
    q: Optional[str] = Query(None, description="Search query text"),
    min_position: Optional[float] = Query(None, description="Minimum average position"),
    max_position: Optional[float] = Query(None, description="Maximum average position"),
    min_clicks: Optional[int] = Query(None, ge=0, description="Minimum clicks"),
    min_impressions: Optional[int] = Query(None, ge=0, description="Minimum impressions"),
    session: AsyncSession = Depends(get_db),
):
    """Retrieve paginated and filtered keyword analytics table."""
    project = await ProjectRepository.get_by_id(session, project_id)
    if not project:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Project '{project_id}' not found.",
        )

    try:
        start_date = datetime.strptime(start, "%Y-%m-%d").date()
        end_date = datetime.strptime(end, "%Y-%m-%d").date()
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Dates must be in 'YYYY-MM-DD' format.",
        )

    rows, total = await GSCRepository.query_keywords(
        session=session,
        project_id=project_id,
        start_date=start_date,
        end_date=end_date,
        q=q,
        min_position=min_position,
        max_position=max_position,
        min_clicks=min_clicks,
        min_impressions=min_impressions,
        sort_by=sort_by,
        sort_dir=sort_dir,
        page=page,
        page_size=page_size,
    )

    items = [KeywordRow(**r) for r in rows]
    return PaginatedResponse.create(
        items=items,
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get("/distribution", response_model=KeywordDistributionResponse)
async def get_keywords_distribution(
    project_id: uuid.UUID,
    start: str = Query(..., description="Start date (YYYY-MM-DD)"),
    end: str = Query(..., description="End date (YYYY-MM-DD)"),
    session: AsyncSession = Depends(get_db),
):
    """Keyword count distribution across Search Console average-position categories."""
    project = await ProjectRepository.get_by_id(session, project_id)
    if not project:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Project '{project_id}' not found.",
        )

    try:
        start_date = datetime.strptime(start, "%Y-%m-%d").date()
        end_date = datetime.strptime(end, "%Y-%m-%d").date()
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Dates must be in 'YYYY-MM-DD' format.",
        )

    buckets = await get_position_distribution(
        session=session,
        project_id=project_id,
        start_date=start_date,
        end_date=end_date,
    )
    return KeywordDistributionResponse(buckets=buckets)


@router.get("/export")
async def export_keywords_csv(
    project_id: uuid.UUID,
    start: str = Query(..., description="Start date (YYYY-MM-DD)"),
    end: str = Query(..., description="End date (YYYY-MM-DD)"),
    sort_by: Literal["impressions", "clicks", "ctr", "position", "query"] = Query(
        "impressions", description="Sort column"
    ),
    sort_dir: Literal["asc", "desc"] = Query("desc", description="Sort direction"),
    q: Optional[str] = Query(None, description="Search query text"),
    min_position: Optional[float] = Query(None, description="Minimum average position"),
    max_position: Optional[float] = Query(None, description="Maximum average position"),
    min_clicks: Optional[int] = Query(None, ge=0, description="Minimum clicks"),
    min_impressions: Optional[int] = Query(None, ge=0, description="Minimum impressions"),
    session: AsyncSession = Depends(get_db),
):
    """Export filtered keyword analytics as CSV with formula injection sanitization."""
    project = await ProjectRepository.get_by_id(session, project_id)
    if not project:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Project '{project_id}' not found.",
        )

    try:
        start_date = datetime.strptime(start, "%Y-%m-%d").date()
        end_date = datetime.strptime(end, "%Y-%m-%d").date()
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Dates must be in 'YYYY-MM-DD' format.",
        )

    # Fetch all matching rows without pagination for export
    rows, _ = await GSCRepository.query_keywords(
        session=session,
        project_id=project_id,
        start_date=start_date,
        end_date=end_date,
        q=q,
        min_position=min_position,
        max_position=max_position,
        min_clicks=min_clicks,
        min_impressions=min_impressions,
        sort_by=sort_by,
        sort_dir=sort_dir,
        page=1,
        page_size=0,
    )

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow([
        "Query",
        "Clicks",
        "Impressions",
        "CTR",
        "Average Position",
        "Distinct Pages",
        "First Seen Date",
        "Last Seen Date",
    ])

    for row in rows:
        ctr_val = f"{row['ctr']:.4f}" if row.get("ctr") is not None else ""
        pos_val = f"{row['position']:.2f}" if row.get("position") is not None else ""
        writer.writerow([
            _sanitize_csv_cell(row.get("query")),
            row.get("clicks", 0),
            row.get("impressions", 0),
            ctr_val,
            pos_val,
            row.get("pages", 1),
            _sanitize_csv_cell(row.get("first_seen_date")),
            _sanitize_csv_cell(row.get("last_seen_date")),
        ])

    csv_data = output.getvalue()
    output.close()

    filename = f"keywords_{project_id}_{start}_{end}.csv"
    return StreamingResponse(
        io.StringIO(csv_data),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )

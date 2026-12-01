import csv
import io
import uuid
from datetime import datetime
from typing import Literal, Optional
from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.repositories.gsc_repo import GSCRepository
from app.repositories.project_repo import ProjectRepository
from app.schemas.pages import PageRow
from app.schemas.project import PaginatedResponse

router = APIRouter(prefix="/projects/{project_id}/pages", tags=["pages"])


def _sanitize_csv_cell(value: Optional[object]) -> str:
    """Sanitize cell contents to prevent CSV / spreadsheet formula injection."""
    if value is None:
        return ""
    val_str = str(value)
    if val_str and val_str[0] in ("=", "+", "-", "@"):
        return "\t" + val_str
    return val_str


@router.get("", response_model=PaginatedResponse[PageRow])
async def get_pages(
    project_id: uuid.UUID,
    start: str = Query(..., description="Start date (YYYY-MM-DD)"),
    end: str = Query(..., description="End date (YYYY-MM-DD)"),
    page: int = Query(1, ge=1, description="Page number"),
    page_size: int = Query(50, ge=1, le=500, description="Page size"),
    sort_by: Literal["clicks", "impressions", "ctr", "position", "page"] = Query(
        "clicks", description="Sort column"
    ),
    sort_dir: Literal["asc", "desc"] = Query("desc", description="Sort direction"),
    q: Optional[str] = Query(None, description="URL search string"),
    session: AsyncSession = Depends(get_db),
):
    """Retrieve paginated and filtered pages analytics table."""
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

    rows, total = await GSCRepository.query_pages(
        session=session,
        project_id=project_id,
        start_date=start_date,
        end_date=end_date,
        q=q,
        sort_by=sort_by,
        sort_dir=sort_dir,
        page=page,
        page_size=page_size,
    )

    items = [PageRow(**r) for r in rows]
    return PaginatedResponse.create(
        items=items,
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get("/export")
async def export_pages_csv(
    project_id: uuid.UUID,
    start: str = Query(..., description="Start date (YYYY-MM-DD)"),
    end: str = Query(..., description="End date (YYYY-MM-DD)"),
    sort_by: Literal["clicks", "impressions", "ctr", "position", "page"] = Query(
        "clicks", description="Sort column"
    ),
    sort_dir: Literal["asc", "desc"] = Query("desc", description="Sort direction"),
    q: Optional[str] = Query(None, description="URL search string"),
    session: AsyncSession = Depends(get_db),
):
    """Export filtered pages analytics as CSV with formula injection sanitization."""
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

    rows, _ = await GSCRepository.query_pages(
        session=session,
        project_id=project_id,
        start_date=start_date,
        end_date=end_date,
        q=q,
        sort_by=sort_by,
        sort_dir=sort_dir,
        page=1,
        page_size=0,
    )

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow([
        "Page URL",
        "Clicks",
        "Impressions",
        "CTR",
        "Average Position",
        "Distinct Keywords",
    ])

    for row in rows:
        ctr_val = f"{row['ctr']:.4f}" if row.get("ctr") is not None else ""
        pos_val = f"{row['position']:.2f}" if row.get("position") is not None else ""
        writer.writerow([
            _sanitize_csv_cell(row.get("page")),
            row.get("clicks", 0),
            row.get("impressions", 0),
            ctr_val,
            pos_val,
            row.get("keyword_count", 0),
        ])

    csv_data = output.getvalue()
    output.close()

    filename = f"pages_{project_id}_{start}_{end}.csv"
    return StreamingResponse(
        io.StringIO(csv_data),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )

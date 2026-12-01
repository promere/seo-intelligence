from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.logging import logger

router = APIRouter(tags=["health"])


@router.get("/healthz/live")
async def liveness():
    """Liveness probe to check if the application process is running."""
    return {"status": "ok"}


@router.get("/healthz/ready")
async def readiness(session: AsyncSession = Depends(get_db)):
    """Readiness probe to verify database connectivity."""
    try:
        await session.execute(text("SELECT 1"))
        return {"status": "ok", "db": "ok"}
    except Exception as exc:
        logger.error("Readiness check failed - database unreachable", error=str(exc))
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"status": "unavailable", "db": "unreachable", "error": str(exc)},
        )

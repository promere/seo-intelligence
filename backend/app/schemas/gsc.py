from datetime import date
from typing import List, Optional
from pydantic import BaseModel, Field

from app.schemas.jobs import SyncJobResponse


class GSCPropertyItem(BaseModel):
    property_uri: str
    permission_level: str
    is_verified: bool


class TestConnectionResponse(BaseModel):
    ok: bool
    property_accessible: bool
    message: str


class HistoricalProgress(BaseModel):
    total: int = 0
    complete: int = 0
    pct: float = 0.0
    is_running: bool = False


class SyncStatusResponse(BaseModel):
    latest_sync_job: Optional[SyncJobResponse] = None
    historical_progress: Optional[HistoricalProgress] = None
    latest_data_date: Optional[str] = None
    finalized_through: Optional[str] = None
    total_records: int = 0


class HistoricalSyncRequest(BaseModel):
    start_date: Optional[date] = Field(None, description="Start date in YYYY-MM-DD format")
    end_date: Optional[date] = Field(None, description="End date in YYYY-MM-DD format")

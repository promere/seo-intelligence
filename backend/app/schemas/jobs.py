import uuid
from datetime import datetime
from typing import Any, Dict, Optional
from pydantic import BaseModel, ConfigDict, Field


class SyncJobResponse(BaseModel):
    id: uuid.UUID
    project_id: uuid.UUID
    job_type: str
    status: str
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    records_imported: int = 0
    api_requests: int = 0
    error_message: Optional[str] = None
    metadata: Dict[str, Any] = Field(default_factory=dict, alias="metadata_")
    created_at: datetime

    model_config = ConfigDict(from_attributes=True, populate_by_name=True)


class PartitionSummary(BaseModel):
    total: int = 0
    complete: int = 0
    failed: int = 0
    in_progress: int = 0
    pending: int = 0


class JobDetailResponse(BaseModel):
    sync_job: SyncJobResponse
    partition_summary: PartitionSummary


class JobResponse(SyncJobResponse):
    pass

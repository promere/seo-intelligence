"""Pydantic schemas for request/response serialization and validation."""

from app.schemas.project import (
    ProjectBase,
    ProjectCreate,
    ProjectUpdate,
    ProjectResponse,
    PaginatedResponse,
)
from app.schemas.gsc import (
    GSCPropertyItem,
    TestConnectionResponse,
    HistoricalProgress,
    SyncStatusResponse,
    HistoricalSyncRequest,
)
from app.schemas.jobs import (
    SyncJobResponse,
    PartitionSummary,
    JobDetailResponse,
    JobResponse,
)
from app.schemas.dashboard import (
    PeriodKpi,
    ComparisonDeltas,
    KpisData,
    TrendItem,
    DeviceDistributionItem,
    CountryDistributionItem,
    DataFreshness,
    DashboardResponse,
)
from app.schemas.keywords import (
    KeywordRow,
    KeywordDistributionResponse,
)
from app.schemas.pages import (
    PageRow,
)

__all__ = [
    "ProjectBase",
    "ProjectCreate",
    "ProjectUpdate",
    "ProjectResponse",
    "PaginatedResponse",
    "GSCPropertyItem",
    "TestConnectionResponse",
    "HistoricalProgress",
    "SyncStatusResponse",
    "HistoricalSyncRequest",
    "SyncJobResponse",
    "PartitionSummary",
    "JobDetailResponse",
    "JobResponse",
    "PeriodKpi",
    "ComparisonDeltas",
    "KpisData",
    "TrendItem",
    "DeviceDistributionItem",
    "CountryDistributionItem",
    "DataFreshness",
    "DashboardResponse",
    "KeywordRow",
    "KeywordDistributionResponse",
    "PageRow",
]

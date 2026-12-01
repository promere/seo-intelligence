from typing import Dict, List, Optional
from pydantic import BaseModel
from app.schemas.gsc import HistoricalProgress


class PeriodKpi(BaseModel):
    clicks: Optional[int]
    impressions: Optional[int]
    disclosed_query_clicks: Optional[int] = None
    ctr: Optional[float] = None
    position: Optional[float] = None
    keyword_count: int
    page_count: int
    start_date: str
    end_date: str
    finalized: bool
    covered_days: int
    requested_days: int


class ComparisonDeltas(BaseModel):
    clicks: Optional[float] = None
    impressions: Optional[float] = None
    ctr_pct: Optional[float] = None
    position: Optional[float] = None
    keyword_count: Optional[float] = None
    page_count: Optional[float] = None


class KpisData(BaseModel):
    period: PeriodKpi
    comparison: Optional[PeriodKpi] = None
    deltas: Optional[ComparisonDeltas] = None


class TrendItem(BaseModel):
    date: str
    clicks: int
    impressions: int
    ctr: Optional[float] = None
    position: Optional[float] = None


class DeviceDistributionItem(BaseModel):
    device: str
    clicks: int
    impressions: int


class CountryDistributionItem(BaseModel):
    country: str
    clicks: int
    impressions: int


class DataFreshness(BaseModel):
    latest_data_date: Optional[str] = None
    finalized_through: Optional[str] = None
    last_sync_at: Optional[str] = None
    has_preliminary_data: bool = False
    historical_sync_progress: Optional[HistoricalProgress] = None


class DashboardResponse(BaseModel):
    kpis: KpisData
    trend: List[TrendItem]
    device_distribution: List[DeviceDistributionItem]
    country_distribution: List[CountryDistributionItem]
    position_distribution: Dict[str, int]
    data_freshness: DataFreshness
    has_data: bool
    disclaimer: str

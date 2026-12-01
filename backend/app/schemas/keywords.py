from typing import Dict, Optional
from pydantic import BaseModel


class KeywordRow(BaseModel):
    query: str
    clicks: int
    impressions: int
    ctr: Optional[float] = None  # null means no data, not 0
    position: Optional[float] = None  # null means no data
    pages: Optional[int]  # distinct pages this query appeared on
    first_seen_date: Optional[str] = None
    last_seen_date: Optional[str] = None


class KeywordDistributionResponse(BaseModel):
    buckets: Dict[str, int]

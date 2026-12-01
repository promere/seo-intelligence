from typing import Optional
from pydantic import BaseModel


class PageRow(BaseModel):
    page: str
    clicks: int
    impressions: int
    ctr: Optional[float] = None
    position: Optional[float] = None
    keyword_count: int

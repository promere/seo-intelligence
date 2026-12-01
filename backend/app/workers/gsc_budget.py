from datetime import datetime
from zoneinfo import ZoneInfo

from sqlalchemy.dialects.sqlite import insert

from app.models.gsc import GSCRequestBudget

from app.core.config import settings
from app.core.database import async_engine
from app.integrations.base import GSCQuotaExceededError


class DailyBudgetExhausted(GSCQuotaExceededError):
    """The local request budget resets on the next reporting day."""


async def reserve_request(historical=False) -> None:
    """Count attempts before sending them, including failed calls and retries."""
    day = datetime.now(ZoneInfo("America/Los_Angeles")).date()
    limit=settings.gsc_daily_quota_limit
    if historical:
        limit=max(1,limit-min(120,max(1,limit//10)))
    budget = GSCRequestBudget.__table__
    statement = insert(budget).values(date=day, requests=1).on_conflict_do_update(
        index_elements=[budget.c.date],
        set_={"requests": budget.c.requests + 1},
        where=budget.c.requests < limit,
    ).returning(budget.c.requests)
    async with async_engine.begin() as connection:
        reserved = await connection.scalar(statement)
    if reserved is None:
        raise DailyBudgetExhausted("Daily request budget exhausted. Sync resumes on the next Pacific reporting day.")

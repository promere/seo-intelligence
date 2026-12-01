import json
import random
import time
from contextvars import ContextVar
from collections.abc import Callable
from typing import Any, Dict, List, Tuple
import httplib2
from googleapiclient.errors import HttpError

from app.core.logging import logger
from app.integrations.base import GSCAPIError, GSCQuotaExceededError


reserve_search_request: ContextVar[Callable[[], None] | None] = ContextVar(
    'reserve_search_request', default=None,
)


def _is_quota_error(error: HttpError) -> bool:
    """Check if the HttpError represents quota exhaustion."""
    if error.resp.status in (429, 403):
        try:
            content = json.loads(error.content.decode("utf-8"))
            reasons = [
                e.get("reason", "")
                for e in content.get("error", {}).get("errors", [])
            ]
            quota_reasons = {"quotaExceeded", "dailyLimitExceeded", "rateLimitExceeded", "userRateLimitExceeded"}
            if any(r in quota_reasons for r in reasons):
                return True
            message = content.get("error", {}).get("message", "").lower()
            if "quota" in message or "limit" in message:
                return True
        except Exception:
            pass
    return False


def _parse_row(raw_row: Dict[str, Any], dimensions: List[str]) -> Dict[str, Any]:
    """Transform raw GSC row into standard dictionary matching dimension schema."""
    keys = raw_row.get("keys", [])
    if len(keys) != len(dimensions):
        raise GSCAPIError("Search Console returned an unexpected dimension count.")

    return {
        "clicks": int(raw_row["clicks"]),
        "impressions": int(raw_row["impressions"]),
        "ctr": float(raw_row["ctr"]) if raw_row.get("ctr") is not None else None,
        "position": float(raw_row["position"]) if raw_row.get("position") is not None else None,
        **dict(zip(dimensions, keys, strict=True)),
    }


def fetch_search_analytics_page(
    service: Any,
    site_url: str,
    start_date: str,
    end_date: str,
    dimensions: List[str],
    search_type: str = "web",
    row_limit: int = 25000,
    start_row: int = 0,
) -> Tuple[List[Dict[str, Any]], int]:
    """Fetch a single page of Search Console analytics data with exponential backoff.

    Returns:
        (rows, api_requests_made)
    """
    request_body: Dict[str, Any] = {
        "startDate": start_date,
        "endDate": end_date,
        "type": search_type,
        "aggregationType": "auto" if "page" in dimensions else "byProperty",
        "dataState": "final",
        "rowLimit": row_limit,
        "startRow": start_row,
    }
    if dimensions:
        request_body["dimensions"] = dimensions

    max_attempts = 6
    for attempt in range(1, max_attempts + 1):
        reserve = reserve_search_request.get()
        if reserve is not None:
            reserve()
        try:
            response = service.searchanalytics().query(siteUrl=site_url, body=request_body).execute()
            rows = [_parse_row(row, dimensions) for row in response.get("rows", [])]
            expected = "byPage" if "page" in dimensions else "byProperty"
            aggregation = response.get("responseAggregationType") or expected
            if aggregation != expected:
                raise GSCAPIError("Unexpected Search Console aggregation type.")
            for row in rows:
                row["aggregation_type"] = aggregation
            return rows, attempt
        except HttpError as error:
            status = error.resp.status
            if _is_quota_error(error):
                raise GSCQuotaExceededError("Google Search Console quota exhausted.") from error
            if status not in (429, 500, 502, 503, 504) or attempt == max_attempts:
                raise GSCAPIError(f"Search Console API returned HTTP {status}.") from error
        except (OSError, httplib2.ServerNotFoundError) as error:
            if attempt == max_attempts:
                raise GSCAPIError("Search Console connection failed after retries.") from error
        except (TypeError, ValueError, KeyError) as error:
            raise GSCAPIError("Search Console returned malformed performance data.") from error

        delay = min(2 ** (attempt - 1), 64) * random.uniform(0.8, 1.2)
        logger.warning("Retrying Search Console API request", attempt=attempt, delay_seconds=round(delay, 2))
        time.sleep(delay)

    raise RuntimeError("Search Console retry loop ended unexpectedly.")


def fetch_all_search_analytics(
    service: Any,
    site_url: str,
    start_date: str,
    end_date: str,
    dimensions: List[str],
    search_type: str = "web",
) -> Tuple[List[Dict[str, Any]], int]:
    """Fetches all pages for given dimensions and date range.

    Raises on any unrecoverable error so caller handles partition failure.
    """
    page_size = 25000
    start_row = 0
    all_rows: List[Dict[str, Any]] = []
    total_api_requests = 0

    while True:
        rows, requests_made = fetch_search_analytics_page(
            service=service,
            site_url=site_url,
            start_date=start_date,
            end_date=end_date,
            dimensions=dimensions,
            search_type=search_type,
            row_limit=page_size,
            start_row=start_row,
        )
        total_api_requests += requests_made
        all_rows.extend(rows)

        if len(rows) < page_size or len(all_rows) >= 50_000:
            break

        start_row += page_size

    return all_rows, total_api_requests

"""Google Search Console integration package."""

from app.integrations.google_search_console.auth import (
    get_gsc_service,
    validate_credentials,
)
from app.integrations.google_search_console.client import (
    fetch_search_analytics_page,
    fetch_all_search_analytics,
)
from app.integrations.google_search_console.sites import (
    list_sites,
    get_site,
)

__all__ = [
    "get_gsc_service",
    "validate_credentials",
    "fetch_search_analytics_page",
    "fetch_all_search_analytics",
    "list_sites",
    "get_site",
]
